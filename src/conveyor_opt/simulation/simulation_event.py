from dataclasses import dataclass


@dataclass(frozen=True)
class SimulationEvent:
    time: float
    kind: str
    workpiece_id: str
    station_id: int | None = None

