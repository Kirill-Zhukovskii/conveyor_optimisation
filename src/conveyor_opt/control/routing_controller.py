from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState


class RoutingController:
    """Baseline rule: type N is processed at station N."""

    def __init__(self, station_id: int, system_type: int,
                 mode: RoutingMode = RoutingMode.BASELINE) -> None:
        self.station_id = station_id
        self.system_type = system_type
        self.mode = mode

    def decide(self, state: SensorState, assigned_station_id=None) -> ActuatorCommand:
        belongs_here = (
            assigned_station_id == self.station_id
            if assigned_station_id is not None
            else state.workpiece_type == self.system_type
        )
        belongs_here = belongs_here or state.is_last_station
        if belongs_here:
            if not state.system_full:
                return ActuatorCommand(piston_push=True)
            if not state.is_last_station and not state.next_system_full:
                return ActuatorCommand(conveyor_move=True)
            return ActuatorCommand()
        elif belongs_here == False and not state.system_full and state.next_system_full and not state.is_last_station:
            return ActuatorCommand(piston_push=True)
        return ActuatorCommand(
            conveyor_move=not state.next_system_full and not state.is_last_station
        )

