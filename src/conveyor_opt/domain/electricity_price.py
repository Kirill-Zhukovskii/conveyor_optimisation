from dataclasses import dataclass


@dataclass(frozen=True)
class ElectricityPrice:
    start_minute: float
    price_per_kwh: float

