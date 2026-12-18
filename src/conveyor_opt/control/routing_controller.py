from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState


class RoutingController:
    """A destination from either IT or OT takes priority over type routing."""

    def __init__(self, station_id: int, system_type: int,
                 mode: RoutingMode = RoutingMode.BASELINE) -> None:
        self.station_id = station_id
        self.system_type = system_type
        self.mode = mode

    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        assigned = assigned_station_id is not None
        if self.mode == RoutingMode.OPTIMIZED and not assigned:
            raise ValueError("optimized routing requires an assigned station")
        can_forward = not (state.is_last_station or state.next_system_full)
        local = (assigned_station_id == self.station_id if assigned else
                 state.workpiece_type == self.system_type or not can_forward)
        if local and not state.system_full:
            return ActuatorCommand(piston_push=True)
        # A full destination must hold an assigned piece. Unassigned pieces
        # can overflow to the next sorter.
        return ActuatorCommand(conveyor_move=can_forward and not (assigned and local))

