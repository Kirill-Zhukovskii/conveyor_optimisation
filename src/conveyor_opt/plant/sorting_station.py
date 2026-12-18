from __future__ import annotations

from conveyor_opt.domain.workpiece import Workpiece
from .sorter_transfer import SorterTransfer
from .transfer_direction import TransferDirection


SORTER_SIZE = 20
TRANSFER_MINUTES = 0.6


class SortingStation:
    """A 20 x 20 sensor position with an animated transfer piston."""

    def __init__(self) -> None:
        self.workpiece: Workpiece | None = None
        self.transfer: SorterTransfer | None = None

    @property
    def sensor_active(self) -> bool:
        return self.workpiece is not None

    @property
    def is_busy(self) -> bool:
        return self.transfer is not None

    def receive(self, workpiece: Workpiece) -> bool:
        if self.workpiece is not None:
            return False
        self.workpiece = workpiece
        return True

    def begin_transfer(self, direction: TransferDirection) -> bool:
        if self.workpiece is None or self.transfer is not None:
            return False
        self.transfer = SorterTransfer(direction)
        return True

    def update(self, dt_minutes: float) -> tuple[Workpiece, TransferDirection] | None:
        if self.transfer is None or self.workpiece is None:
            return None
        self.transfer.progress = min(1.0, self.transfer.progress + dt_minutes / TRANSFER_MINUTES)
        if self.transfer.progress < 1.0 - 1e-9:
            return None
        result = (self.workpiece, self.transfer.direction)
        self.workpiece = None
        self.transfer = None
        return result

