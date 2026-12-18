from conveyor_opt.backlog_generator import PROJECT_ROOT, generate_backlog
from conveyor_opt.config_loader import load_config
from conveyor_opt.control import ControllerFactory
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.simulation.price_schedule import PriceSchedule


def generate_line(number_of_workpieces: int, seed: int | None = None,
                  electricity_price_per_kwh: float = 0.20,
                  price_schedule: PriceSchedule | None = None,
                  station_configs: list[StationConfig] | None = None,
                  workpiece_release_interval_minutes: float | None = None,
                  ) -> BaselinePhysicalEngine:
    """Generate a FIFO backlog for the demo line or a custom station list."""
    if number_of_workpieces < 1:
        raise ValueError("number_of_workpieces must be at least 1")

    if station_configs is None:
        config = load_config(PROJECT_ROOT / "config.json")
        station_configs = config.power_stations
        if workpiece_release_interval_minutes is None:
            workpiece_release_interval_minutes = config.workpiece_release_interval_minutes
    elif workpiece_release_interval_minutes is None:
        workpiece_release_interval_minutes = BaselinePhysicalEngine.FEED_INTERVAL_MINUTES
    workpieces = generate_backlog(
        number_of_workpieces, seed, workpiece_release_interval_minutes
    )
    return create_line(
        workpieces, station_configs, electricity_price_per_kwh, price_schedule,
        workpiece_release_interval_minutes,
    )


def create_line(workpieces: list[Workpiece], stations: list[StationConfig],
                electricity_price_per_kwh: float = 0.20,
                price_schedule: PriceSchedule | None = None,
                workpiece_release_interval_minutes: float = BaselinePhysicalEngine.FEED_INTERVAL_MINUTES,
                routing_mode: RoutingMode = RoutingMode.BASELINE,
                ot_tolerance_percent: float = 10.0,
                controller_factory: ControllerFactory | None = None,
                ) -> BaselinePhysicalEngine:
    """Create the physical line from an already generated backlog."""
    return BaselinePhysicalEngine(
        stations, workpieces, electricity_price_per_kwh, price_schedule,
        workpiece_release_interval_minutes, routing_mode,
        ot_tolerance_percent=ot_tolerance_percent,
        controller_factory=controller_factory,
    )

