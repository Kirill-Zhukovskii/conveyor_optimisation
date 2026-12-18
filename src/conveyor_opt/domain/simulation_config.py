from dataclasses import dataclass

from .station_config import StationConfig


@dataclass(frozen=True)
class SimulationConfig:
    electricity_start: str
    electricity_price_file: str
    power_stations: list[StationConfig]
    number_of_workpieces: int
    random_seed: int | None
    workpiece_release_interval_minutes: float
    ot_tolerance_percent: float = 10.0

