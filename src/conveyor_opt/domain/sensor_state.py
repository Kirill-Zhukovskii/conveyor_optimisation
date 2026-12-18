from dataclasses import dataclass, field


@dataclass(frozen=True)
class SensorState:
    station_id: int
    workpiece_type: int
    system_full: bool
    next_system_full: bool
    is_last_station: bool
    workpiece_id: str | None = None
    transfer_busy: bool = False
    # OPC UA compares snapshots to detect a new routing request. Advancing
    # the clock alone must not invalidate an outstanding command.
    time_minutes: float = field(default=0.0, compare=False)

