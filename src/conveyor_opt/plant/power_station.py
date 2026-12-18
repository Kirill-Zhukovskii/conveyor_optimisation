from __future__ import annotations

from collections import deque

from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.domain.workpiece_status import WorkpieceStatus


QUEUE_WIDTH = 20
QUEUE_HEIGHT = 40


class PowerStation:
    """Finite vertical queue and one automatically starting production machine."""

    def __init__(self, config: StationConfig) -> None:
        self.config = config
        # 10 px workpieces with a small visual gap fit three items in 40 px.
        self.capacity = min(config.buffer_capacity, 3)
        self.queue: deque[Workpiece] = deque()
        self.current: Workpiece | None = None
        self.remaining_minutes = 0.0
        self.paused = False
        self.delay_minutes = 0.0
        self.delay_reported = False
        self.completed: list[Workpiece] = []

    def can_accept(self) -> bool:
        return len(self.queue) < self.capacity

    def accept(self, workpiece: Workpiece) -> bool:
        if not self.can_accept():
            return False
        workpiece.status = WorkpieceStatus.WAITING
        self.queue.append(workpiece)
        return True

    def start_if_possible(self, current_time: float | None = None) -> Workpiece | None:
        if self.current is None and self.queue:
            planned_start = self.queue[0].planned_start_time
            if (planned_start is not None and current_time is not None
                    and current_time + 1e-9 < planned_start):
                return None
            self.current = self.queue.popleft()
            self.delay_minutes = 0.0
            self.delay_reported = False
            self.current.status = WorkpieceStatus.PROCESSING
            self.remaining_minutes = self.config.processing_minutes(self.current.energy_wh)
            return self.current
        return None

    def update(self, dt_minutes: float, current_time: float | None = None) -> Workpiece | None:
        self.start_if_possible(current_time)
        if self.current is None:
            return None
        if self.paused:
            self.delay_minutes += dt_minutes
            return None
        self.remaining_minutes -= dt_minutes
        if self.remaining_minutes > 1e-9:
            return None
        completed = self.current
        completed.status = WorkpieceStatus.FINISHED
        self.completed.append(completed)
        self.current = None
        self.remaining_minutes = 0.0
        return completed

    @property
    def producing(self) -> bool:
        return self.busy and not self.paused

    @property
    def progress(self) -> float:
        if self.current is None:
            return 0.0
        total = self.config.processing_minutes(self.current.energy_wh)
        return max(0.0, min(1.0, 1.0 - self.remaining_minutes / total))

    @property
    def busy(self) -> bool:
        return self.current is not None

