from dataclasses import dataclass

from .workpiece_status import WorkpieceStatus


@dataclass
class Workpiece:
    id: str
    type_id: int
    energy_wh: float
    release_time: float = 0.0
    deadline: int = 1440
    status: WorkpieceStatus = WorkpieceStatus.BACKLOG
    assigned_station_id: int | None = None
    planned_start_time: float | None = None

