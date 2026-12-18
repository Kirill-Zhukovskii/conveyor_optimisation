from __future__ import annotations

from conveyor_opt.control.controller import Controller
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig
from .controller_lights import ControllerLights
from .conveyor import Conveyor
from .power_station import PowerStation
from .sorting_station import SortingStation
from .transfer_direction import TransferDirection


class ConveyorStation:
    def __init__(self, config: StationConfig, controller: Controller,
                 is_last: bool = False) -> None:
        self.config = config
        self.is_last = is_last
        self.conveyor = Conveyor()
        self.sorter = SortingStation()
        self.power_station = PowerStation(config)
        self.controller = controller
        self.lights = ControllerLights()

    def sensors(self, next_station: ConveyorStation | None, time_minutes: float) -> SensorState:
        piece = self.sorter.workpiece
        return SensorState(
            station_id=self.config.station_id,
            workpiece_type=piece.type_id if piece else 0,
            system_full=not self.power_station.can_accept(),
            next_system_full=next_station is None or not next_station.conveyor.can_accept(),
            is_last_station=self.is_last,
            workpiece_id=piece.id if piece else None,
            transfer_busy=self.sorter.is_busy,
            time_minutes=time_minutes,
        )

    def evaluate_controller(self, next_station: ConveyorStation | None,
                            time_minutes: float) -> ActuatorCommand:
        if self.sorter.is_busy:
            command = ActuatorCommand(
                conveyor_move=self.sorter.transfer.direction == TransferDirection.FORWARD,
                piston_push=self.sorter.transfer.direction == TransferDirection.DOWN,
            )
            self._set_lights(next_station, command)
            return command
        if self.sorter.workpiece is None:
            command = ActuatorCommand()
            self._set_lights(next_station, command)
            return command
        command = self.controller.decide(
            self.sensors(next_station, time_minutes),
            assigned_station_id=self.sorter.workpiece.destination,
        )
        self._set_lights(next_station, command)
        return command

    def _set_lights(self, next_station: ConveyorStation | None, command: ActuatorCommand) -> None:
        self.lights = ControllerLights(
            sensor_active=self.sorter.sensor_active,
            system_full=not self.power_station.can_accept(),
            next_system_full=next_station is None or not next_station.conveyor.can_accept(),
            conveyor_move=command.conveyor_move,
            piston_push=command.piston_push,
            production_busy=self.power_station.producing,
        )

    def apply_command(self, command: ActuatorCommand) -> None:
        if command.piston_push:
            # Baseline routing commits to a station only when the push starts.
            if self.sorter.begin_transfer(TransferDirection.DOWN):
                piece = self.sorter.workpiece
                if piece.destination is None:
                    piece.assigned_station_id = self.config.station_id
        elif command.conveyor_move:
            self.sorter.begin_transfer(TransferDirection.FORWARD)

