import csv
from collections.abc import Iterable
from pathlib import Path

from conveyor_opt.domain.workpiece import Workpiece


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

