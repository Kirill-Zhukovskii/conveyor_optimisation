from dataclasses import dataclass


@dataclass(frozen=True)
class ActuatorCommand:
    conveyor_move: bool = False
    piston_push: bool = False

