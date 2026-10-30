from enum import Enum


class WorkpieceStatus(str, Enum):
    BACKLOG = "backlog"
    ON_CONVEYOR = "on_conveyor"
    WAITING = "waiting"
    PROCESSING = "processing"
    FINISHED = "finished"

