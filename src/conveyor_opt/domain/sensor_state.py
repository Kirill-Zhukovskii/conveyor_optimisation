from dataclasses import dataclass


@dataclass(frozen=True)
class SensorState:
    station_id: int
    workpiece_type: int
    system_full: bool
    next_system_full: bool
    is_last_station: bool
    workpiece_id: str | None = None
    transfer_busy: bool = False
    time_minutes: float = 0.0
