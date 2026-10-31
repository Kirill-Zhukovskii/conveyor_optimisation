import csv
from collections.abc import Iterable
from pathlib import Path

from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.domain.workpiece_status import WorkpieceStatus


def save_backlog_csv(workpieces: Iterable[Workpiece], path: str | Path) -> None:
    """Save the initial FIFO backlog in its current queue order."""
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "backlog_position", "workpiece_id", "type_id", "energy_wh",
            "release_time", "deadline", "status",
        ])
        for position, workpiece in enumerate(workpieces, start=1):
            writer.writerow([
                position, workpiece.id, workpiece.type_id, workpiece.energy_wh,
                workpiece.release_time, workpiece.deadline, workpiece.status.value,
            ])


def load_backlog_csv(path: str | Path) -> list[Workpiece]:
    """Load and validate a FIFO backlog saved by ``save_backlog_csv``."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {
            "backlog_position", "workpiece_id", "type_id", "energy_wh",
            "release_time", "deadline", "status",
        }
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("backlog CSV has missing columns")
        rows = list(reader)

    positions = [int(row["backlog_position"]) for row in rows]
    if positions != list(range(1, len(rows) + 1)):
        raise ValueError("backlog_position must be consecutive and start at 1")
    ids = [row["workpiece_id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("workpiece IDs in backlog must be unique")

    workpieces = [
        Workpiece(
            id=row["workpiece_id"],
            type_id=int(row["type_id"]),
            energy_wh=float(row["energy_wh"]),
            release_time=float(row["release_time"]),
            deadline=int(float(row["deadline"])),
            status=WorkpieceStatus(row["status"]),
        )
        for row in rows
    ]
    if not workpieces:
        raise ValueError("backlog CSV cannot be empty")
    if any(workpiece.type_id < 1 for workpiece in workpieces):
        raise ValueError("every workpiece type_id must be positive")
    if any(workpiece.energy_wh <= 0 for workpiece in workpieces):
        raise ValueError("every workpiece energy_wh must be positive")
    if any(workpiece.release_time < 0 for workpiece in workpieces):
        raise ValueError("workpiece release_time cannot be negative")
    if any(workpiece.status != WorkpieceStatus.BACKLOG for workpiece in workpieces):
        raise ValueError("every initial workpiece must have backlog status")
    return workpieces

