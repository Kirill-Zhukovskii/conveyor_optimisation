from dataclasses import dataclass

from conveyor_opt.domain.workpiece import Workpiece


@dataclass
class ConveyorItem:
    workpiece: Workpiece
    x: float = 0.0

