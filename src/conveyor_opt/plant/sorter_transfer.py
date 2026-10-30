from dataclasses import dataclass

from .transfer_direction import TransferDirection


@dataclass
class SorterTransfer:
    direction: TransferDirection
    progress: float = 0.0

