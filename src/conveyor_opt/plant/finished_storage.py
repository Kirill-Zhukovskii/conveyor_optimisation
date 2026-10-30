from conveyor_opt.domain.workpiece import Workpiece


class FinishedStorage:
    def __init__(self) -> None:
        self.workpieces: list[Workpiece] = []

    def add(self, workpiece: Workpiece) -> None:
        self.workpieces.append(workpiece)

