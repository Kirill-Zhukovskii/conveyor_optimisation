from __future__ import annotations

from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.domain.workpiece_status import WorkpieceStatus
from .conveyor_item import ConveyorItem


WORKPIECE_SIZE = 10
CONVEYOR_WIDTH = 100
CONVEYOR_HEIGHT = 20
WORKPIECE_GAP = 3
DEFAULT_SPEED = 20.0


class Conveyor:
    """One 100 x 20 conveyor with collision-safe one-dimensional movement."""

    def __init__(self, speed: float = DEFAULT_SPEED) -> None:
        self.speed = speed  # model units per simulated minute
        self.items: list[ConveyorItem] = []

    def can_accept(self) -> bool:
        return not self.items or min(item.x for item in self.items) >= WORKPIECE_SIZE + WORKPIECE_GAP

    def add_workpiece(self, workpiece: Workpiece) -> bool:
        if not self.can_accept():
            return False
        workpiece.status = WorkpieceStatus.ON_CONVEYOR
        self.items.append(ConveyorItem(workpiece))
        return True

    def update(self, dt_minutes: float, exit_available: bool) -> None:
        if not self.items:
            return
        # Front-most item moves first; following pieces preserve a visible gap.
        ordered = sorted(self.items, key=lambda item: item.x, reverse=True)
        front_limit = CONVEYOR_WIDTH - WORKPIECE_SIZE
        for index, item in enumerate(ordered):
            limit = front_limit if index == 0 else ordered[index - 1].x - WORKPIECE_SIZE - WORKPIECE_GAP
            item.x = min(item.x + self.speed * dt_minutes, max(0.0, limit))
        if not exit_available:
            ordered[0].x = min(ordered[0].x, front_limit)

    def item_at_exit(self) -> ConveyorItem | None:
        if not self.items:
            return None
        front = max(self.items, key=lambda item: item.x)
        return front if front.x >= CONVEYOR_WIDTH - WORKPIECE_SIZE - 1e-6 else None

    def remove_at_exit(self) -> Workpiece | None:
        item = self.item_at_exit()
        if item is None:
            return None
        self.items.remove(item)
        return item.workpiece

