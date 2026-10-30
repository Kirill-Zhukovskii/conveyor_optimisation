from collections import deque

from conveyor_opt.domain.workpiece import Workpiece


class BacklogStorage:
    def __init__(self, workpieces: list[Workpiece]) -> None:
        self.workpieces: deque[Workpiece] = deque(workpieces)

    def peek(self) -> Workpiece | None:
        return self.workpieces[0] if self.workpieces else None

    def add(self, workpiece: Workpiece) -> None:
        self.workpieces.append(workpiece)

    def release(self) -> Workpiece | None:
        return self.workpieces.popleft() if self.workpieces else None

