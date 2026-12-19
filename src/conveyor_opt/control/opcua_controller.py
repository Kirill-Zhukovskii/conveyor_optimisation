"""Use the external controller's current Boolean outputs at each sorter."""
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig


class OpcUaController:
    def __init__(self, config: StationConfig) -> None:
        self.config = config
        self.outputs = ActuatorCommand()

    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        # Never choose an alternative route when the requested motion is blocked.
        command = self.outputs
        if not state.workpiece_id or state.transfer_busy or command.conveyor_move == command.piston_push:
            return ActuatorCommand()
        if command.conveyor_move:
            if state.is_last_station or state.next_system_full or assigned_station_id == state.station_id:
                return ActuatorCommand()
        elif (state.system_full or state.workpiece_type != self.config.system_type
              or assigned_station_id not in (None, state.station_id)):
            return ActuatorCommand()
        return command
