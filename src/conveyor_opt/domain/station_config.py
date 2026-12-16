from dataclasses import dataclass
from math import ceil


@dataclass(frozen=True)
class StationConfig:
    station_id: int
    power_w: float
    buffer_capacity: int = 3
    system_type: int = 1

    def processing_minutes(self, energy_wh: float) -> int:
        return ceil(energy_wh / self.power_w * 60)

