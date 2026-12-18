from __future__ import annotations

from copy import deepcopy

from conveyor_opt.control import ControllerFactory, RoutingController
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.plant.conveyor_station import ConveyorStation
from conveyor_opt.plant.transfer_direction import TransferDirection
from conveyor_opt.plant.backlog_storage import BacklogStorage
from conveyor_opt.plant.finished_storage import FinishedStorage
from .events import EventLogger
from .ot import Negotiation, negotiate
from .power_meter import PowerMeter
from .price_schedule import PriceSchedule


class BaselinePhysicalEngine:
    """Fixed-step physical line with optional OT intervention in either mode."""

    MAX_STEP_MINUTES = 0.05
    FEED_INTERVAL_MINUTES = 12.0
    INITIAL_FEED_DELAY_MINUTES = 1.0

    def __init__(self, configs: list[StationConfig], workpieces: list[Workpiece],
                 electricity_price_per_kwh: float = 0.20,
                 price_schedule: PriceSchedule | None = None,
                 feed_interval_minutes: float | None = None,
                 routing_mode: RoutingMode = RoutingMode.BASELINE,
                 ot_tolerance_percent: float = 10.0,
                 ot_enabled: bool = True,
                 controller_factory: ControllerFactory | None = None) -> None:
        self.controller_factory = controller_factory
        self.ot_tolerance_percent = ot_tolerance_percent
        self.ot_enabled = ot_enabled
        self.negotiations: list[Negotiation] = []
        self.awaiting_review = False
        if routing_mode == RoutingMode.OPTIMIZED:
            missing = [
                workpiece.id for workpiece in workpieces
                if workpiece.assigned_station_id is None
            ]
            if missing:
                raise ValueError(
                    "optimized mode requires a station assignment for every "
                    f"workpiece; missing: {', '.join(missing[:5])}"
                )
            station_ids = {config.station_id for config in configs}
            unknown = [
                workpiece.id for workpiece in workpieces
                if workpiece.assigned_station_id not in station_ids
            ]
            if unknown:
                raise ValueError(
                    "optimized mode contains unknown station assignments for: "
                    + ", ".join(unknown[:5])
                )
        self._initial_configs = deepcopy(configs)
        self._initial_workpieces = deepcopy(workpieces)
        self._electricity_price_per_kwh = electricity_price_per_kwh
        self._price_schedule = price_schedule
        self.routing_mode = routing_mode
        self.feed_interval_minutes = (
            self.FEED_INTERVAL_MINUTES
            if feed_interval_minutes is None
            else feed_interval_minutes
        )
        if self.feed_interval_minutes <= 0:
            raise ValueError("feed_interval_minutes must be positive")
        self.time = 0.0
        self.stations = []
        for index, config in enumerate(configs):
            controller = (controller_factory(config) if controller_factory is not None
                          else RoutingController(config.station_id, config.system_type, routing_mode))
            self.stations.append(ConveyorStation(config, controller, index == len(configs) - 1))
        self.backlog = BacklogStorage(deepcopy(workpieces))
        self.finished = FinishedStorage()
        self.events = EventLogger()
        self.power_meter = PowerMeter(electricity_price_per_kwh, price_schedule)
        # Let the first workpiece remain visible before feeding begins.
        self._feed_cooldown = self.INITIAL_FEED_DELAY_MINUTES

    def reset(self) -> None:
        self.__init__(self._initial_configs, self._initial_workpieces,
                      self._electricity_price_per_kwh, self._price_schedule,
                      self.feed_interval_minutes, self.routing_mode,
                      self.ot_tolerance_percent, self.ot_enabled, self.controller_factory)

    @property
    def feed_ready_in(self) -> float:
        return self._feed_cooldown

    def toggle_station_pause(self, index: int) -> None:
        station = self.stations[index]
        machine = station.power_station
        if not machine.busy or self.awaiting_review:
            return
        machine.paused = not machine.paused
        self.events.record(self.time, "station_pause" if machine.paused else "station_resume",
                           machine.current.id, station.config.station_id)

    def _check_overruns(self) -> None:
        for station in self.stations:
            machine = station.power_station
            if not machine.paused or machine.delay_reported:
                continue
            duration = station.config.processing_minutes(machine.current.energy_wh)
            if machine.delay_minutes + 1e-9 < duration * self.ot_tolerance_percent / 100:
                continue
            machine.delay_reported = True
            self.events.record(self.time, "overrun", machine.current.id, station.config.station_id)
            self.negotiations.append(negotiate(self, station))
            self.awaiting_review = True
            break

    def step(self, dt_minutes: float) -> None:
        remaining = dt_minutes
        while remaining > 1e-9 and not self.awaiting_review:
            step = min(remaining, self.MAX_STEP_MINUTES)
            self._fixed_step(step)
            remaining -= step

    def _fixed_step(self, dt: float) -> None:
        self._feed_cooldown = max(0.0, self._feed_cooldown - dt)
        # Avoid accumulating binary round-off across release and tariff boundaries.
        step_end = round(self.time + dt, 10)

        # Charge and advance only work present at the start of this step.
        # A piece transferred at step_end cannot consume power retroactively.
        self._start_ready_stations(self.time)
        total_power_w = sum(
            station.config.power_w for station in self.stations
            if station.power_station.producing
        )
        self.power_meter.record(self.time, dt, total_power_w)
        for station in self.stations:
            completed = station.power_station.update(dt, self.time)
            if completed is not None:
                self.finished.add(completed)
                self.events.record(step_end, "production_finish", completed.id,
                                   station.config.station_id)

        # Belts move, and their leading pieces enter free sorting stations.
        for station in self.stations:
            station.conveyor.update(dt, exit_available=not station.sorter.sensor_active)
            if not station.sorter.sensor_active:
                workpiece = station.conveyor.remove_at_exit()
                if workpiece is not None:
                    station.sorter.receive(workpiece)
                    self.events.record(step_end, "sorter_arrival", workpiece.id, station.config.station_id)

        # Admit a new item at the interval boundary, after existing belt items move.
        first = self.stations[0]
        next_workpiece = self.backlog.peek()
        if (self._feed_cooldown <= 1e-9
                and next_workpiece is not None
                and step_end + 1e-9 >= next_workpiece.release_time
                and first.conveyor.can_accept()):
            workpiece = self.backlog.release()
            first.conveyor.add_workpiece(workpiece)
            self.events.record(step_end, "backlog_release", workpiece.id, 1)
            self._feed_cooldown = self.feed_interval_minutes

        # Complete only transfers that were already underway.
        for index, station in enumerate(self.stations):
            transfer = station.sorter.update(dt)
            if transfer is None:
                continue
            workpiece, direction = transfer
            if direction == TransferDirection.DOWN:
                if not station.power_station.accept(workpiece):
                    raise RuntimeError("controller allowed transfer into a full power-station queue")
                self.events.record(step_end, "piston_transfer", workpiece.id, station.config.station_id)
            else:
                next_station = self.stations[index + 1]
                if not next_station.conveyor.add_workpiece(workpiece):
                    raise RuntimeError("controller allowed transfer into a blocked conveyor")
                self.events.record(step_end, "forward_transfer", workpiece.id, next_station.config.station_id)

        # A newly freed machine or a fresh arrival can start immediately.
        self._start_ready_stations(step_end)
        for index, station in enumerate(self.stations):
            next_station = self.stations[index + 1] if index + 1 < len(self.stations) else None
            station.apply_command(station.evaluate_controller(next_station, step_end))
        self.time = step_end
        if self.ot_enabled:
            self._check_overruns()

    def _start_ready_stations(self, time: float) -> None:
        for station in self.stations:
            started = station.power_station.start_if_possible()
            if started is not None:
                self.events.record(time, "production_start", started.id, station.config.station_id)

    def is_finished(self) -> bool:
        return (
            not self.backlog.workpieces
            and len(self.finished.workpieces) == len(self._initial_workpieces)
        )

