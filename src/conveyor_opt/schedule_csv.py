import csv
from pathlib import Path

from conveyor_opt.domain.workpiece import Workpiece


def apply_optimized_schedule(workpieces: list[Workpiece], path: str | Path,
                             station_ids: set[int]) -> list[Workpiece]:
    """Attach optimiser decisions while preserving intrinsic type and energy."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {
            "backlog_position", "workpiece_id", "type_id", "planned_feed_time",
            "production_station",
        }
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("optimized schedule CSV has missing columns")
        rows = list(reader)

    by_id = {workpiece.id: workpiece for workpiece in workpieces}
    if len(rows) != len(by_id) or {row["workpiece_id"] for row in rows} != set(by_id):
        raise ValueError("optimized schedule and backlog must contain the same workpiece IDs")
    positions = [int(row["backlog_position"]) for row in rows]
    if sorted(positions) != list(range(1, len(rows) + 1)):
        raise ValueError("schedule backlog_position must be consecutive and start at 1")

    ordered: list[tuple[int, Workpiece]] = []
    for row in rows:
        workpiece = by_id[row["workpiece_id"]]
        if int(row["type_id"]) != workpiece.type_id:
            raise ValueError(f"schedule changes intrinsic type for {workpiece.id}")
        if row.get("energy_wh") not in (None, ""):
            if abs(float(row["energy_wh"]) - workpiece.energy_wh) > 1e-9:
                raise ValueError(f"schedule changes intrinsic energy for {workpiece.id}")
        station_id = int(row["production_station"])
        if station_id not in station_ids:
            raise ValueError(f"unknown production station {station_id} for {workpiece.id}")
        workpiece.release_time = float(row["planned_feed_time"])
        workpiece.assigned_station_id = station_id
        forecast = row.get("production_start")
        workpiece.planned_start_time = float(forecast) if forecast else None
        ordered.append((int(row["backlog_position"]), workpiece))
    return [workpiece for _, workpiece in sorted(ordered)]

