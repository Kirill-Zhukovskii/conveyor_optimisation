import random

from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.simulation.price_schedule import PriceSchedule


ENERGY_BY_TYPE = {1: 100, 2: 200, 3: 150, 4: 250}


def generate_line(number_of_workpieces: int, seed: int | None = None,
                  electricity_price_per_kwh: float = 0.20,
                  price_schedule: PriceSchedule | None = None) -> BaselinePhysicalEngine:
    """Generate a four-station line with a random FIFO workpiece backlog."""
    if number_of_workpieces < 1:
        raise ValueError("number_of_workpieces must be at least 1")

    random_generator = random.Random(seed)
    stations = [
        StationConfig(1, 50, 3),
        StationConfig(2, 100, 3),
        StationConfig(3, 150, 3),
        StationConfig(4, 200, 3),
    ]
    workpieces = [
        _generate_workpiece(index, random_generator)
        for index in range(1, number_of_workpieces + 1)
    ]
    return BaselinePhysicalEngine(
        stations, workpieces, electricity_price_per_kwh, price_schedule
    )


def _generate_workpiece(index: int, random_generator: random.Random) -> Workpiece:
    type_id = random_generator.randint(1, 4)
    return Workpiece(f"WP{index:03d}", type_id, ENERGY_BY_TYPE[type_id])

