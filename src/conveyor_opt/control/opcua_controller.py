"""One external routing decision per live sorter request. No network I/O here."""
from itertools import count

from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig


class OpcUaController:
    # Continue numbering across resets so old client outputs cannot be reused.
    _sequence = count(1)

    def __init__(self, config: StationConfig) -> None:
        self.config = config
        self.request_id = 0
        self.ack_id = 0
        self.result = "Idle"
        self._request: tuple[SensorState, int | None] | None = None
        self._pending: ActuatorCommand | None = None

    def observe(self, state: SensorState, destination: int | None, enabled: bool) -> None:
        waiting = enabled and state.workpiece_id is not None and not state.transfer_busy
        request = (state, destination) if waiting else None
        if request != self._request:
            self._request = request
            self.request_id = next(self._sequence) if waiting else 0
            self._pending = None

    def submit(self, command_id: int, command: ActuatorCommand) -> None:
        if self.request_id and command_id == self.request_id and self._pending is None:
            self._pending = command

    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        # A change in the physical inputs invalidates a decision in flight.
        self.observe(state, assigned_station_id, True)
        command = self._pending
        if command is None:
            return ActuatorCommand()

        self.ack_id = self.request_id
        self.request_id = 0
        self._request = self._pending = None
        reason = self._reject_reason(state, assigned_station_id, command)
        self.result = reason or "Accepted"
        return ActuatorCommand() if reason else command

    def _reject_reason(self, state: SensorState, destination: int | None,
                       command: ActuatorCommand) -> str:
        if command.conveyor_move == command.piston_push:
            return "Select exactly one output"
        if command.conveyor_move:
            if destination == state.station_id:
                return "Assigned to this station"
            if state.is_last_station or state.next_system_full:
                return "Cannot forward"
        else:
            if destination is not None and destination != state.station_id:
                return "Assigned elsewhere"
            if state.workpiece_type != self.config.system_type:
                return "Incompatible type"
            if state.system_full:
                return "Buffer full"
        return ""
