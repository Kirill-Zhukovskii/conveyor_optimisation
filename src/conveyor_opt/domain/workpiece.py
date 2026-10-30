from dataclasses import dataclass

from .workpiece_status import WorkpieceStatus


@dataclass
class Workpiece:
    id: str
    type_id: int
    energy_wh: float
    release_time: int = 0
    deadline: int = 1440
    status: WorkpieceStatus = WorkpieceStatus.BACKLOG

