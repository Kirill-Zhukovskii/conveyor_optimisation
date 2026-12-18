from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState


class RoutingController:
    """Honor IT and OT destinations, using type routing for unassigned pieces."""

    def __init__(self, station_id: int, system_type: int,
                 mode: RoutingMode = RoutingMode.BASELINE) -> None:
        self.station_id = station_id
        self.system_type = system_type
        self.mode = mode

    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        assigned = assigned_station_id is not None
        if not assigned and self.mode == RoutingMode.OPTIMIZED:
            raise ValueError("optimized routing requires an assigned station")

        can_forward = not state.is_last_station and not state.next_system_full
        if assigned:
            belongs_here = assigned_station_id == self.station_id
        else:
            belongs_here = state.workpiece_type == self.system_type or not can_forward

        # A fixed destination must wait for space. Only unassigned pieces
        # can overflow to another station when the local buffer is full.
        if belongs_here and (assigned or not state.system_full):
            return ActuatorCommand(piston_push=not state.system_full)
        return ActuatorCommand(conveyor_move=can_forward)

