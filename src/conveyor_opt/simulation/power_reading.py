from dataclasses import dataclass


@dataclass(frozen=True)
class PowerReading:
    time_minute: float
    total_power_w: float
    interval_energy_kwh: float
    price_per_kwh: float
    interval_cost: float
    cumulative_energy_kwh: float
    cumulative_cost: float

