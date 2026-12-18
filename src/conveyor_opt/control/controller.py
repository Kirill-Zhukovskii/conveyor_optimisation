"""Synchronous boundary between a simulated sorter and its controller."""
from typing import Callable, Protocol

from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig


class Controller(Protocol):
    def decide(self, state: SensorState,
               assigned_station_id: int | None = None) -> ActuatorCommand:
        """Return a sorter command, or an empty command to hold the piece."""
        ...


ControllerFactory = Callable[[StationConfig], Controller]
