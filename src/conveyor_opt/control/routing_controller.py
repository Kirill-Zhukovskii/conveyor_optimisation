from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState


class RoutingController:
    """Route by detected type in baseline mode or by solver assignment."""

    def __init__(self, station_id: int, system_type: int,
                 mode: RoutingMode = RoutingMode.BASELINE) -> None:
        self.station_id = station_id
        self.system_type = system_type
        self.mode = mode

    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        if self.mode == RoutingMode.OPTIMIZED:
            return self._decide_optimized(state, assigned_station_id)
        return self._decide_baseline(state)

    def _decide_optimized(self, state: SensorState,
                          assigned_station_id: int | None) -> ActuatorCommand:
        if assigned_station_id is None:
            raise ValueError("optimized routing requires an assigned station")
        if assigned_station_id == self.station_id:
            return (
                ActuatorCommand(piston_push=True)
                if not state.system_full
                else ActuatorCommand()
            )
        # A scheduled piece must never be accepted by an unassigned station.
        # If the next conveyor is occupied, it waits on the current sorter.
        return ActuatorCommand(
            conveyor_move=not state.next_system_full and not state.is_last_station
        )

    def _decide_baseline(self, state: SensorState) -> ActuatorCommand:
        belongs_here = state.workpiece_type == self.system_type
        belongs_here = belongs_here or state.is_last_station
        if belongs_here:
            if not state.system_full:
                return ActuatorCommand(piston_push=True)
            if not state.is_last_station and not state.next_system_full:
                return ActuatorCommand(conveyor_move=True)
            return ActuatorCommand()
        elif (not belongs_here and not state.system_full
              and state.next_system_full and not state.is_last_station):
            return ActuatorCommand(piston_push=True)
        return ActuatorCommand(
            conveyor_move=not state.next_system_full and not state.is_last_station
        )

