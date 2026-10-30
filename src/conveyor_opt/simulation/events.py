from .simulation_event import SimulationEvent


class EventLogger:
    def __init__(self) -> None:
        self.events: list[SimulationEvent] = []

    def record(self, time: float, kind: str, workpiece_id: str,
               station_id: int | None = None) -> None:
        self.events.append(SimulationEvent(time, kind, workpiece_id, station_id))

