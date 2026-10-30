from dataclasses import dataclass


@dataclass
class ControllerLights:
    sensor_active: bool = False
    system_full: bool = False
    next_system_full: bool = False
    conveyor_move: bool = False
    piston_push: bool = False
    production_busy: bool = False

