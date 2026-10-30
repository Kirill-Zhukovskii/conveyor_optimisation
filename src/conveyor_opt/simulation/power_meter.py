import csv
from pathlib import Path

from .power_reading import PowerReading
from .price_schedule import PriceSchedule


class PowerMeter:
    def __init__(self, price_per_kwh: float = 0.20,
                 price_schedule: PriceSchedule | None = None) -> None:
        self.price_schedule = price_schedule or PriceSchedule.constant(price_per_kwh)
        self.price_per_kwh = self.price_schedule.get_price(0)
        self.current_power_w = 0.0
        self.energy_kwh = 0.0
        self.electricity_cost = 0.0
        self.readings: list[PowerReading] = []

    def record(self, time_minute: float, dt_minutes: float, total_power_w: float) -> None:
        self.price_per_kwh = self.price_schedule.get_price(time_minute)
        interval_energy = total_power_w * dt_minutes / 60.0 / 1000.0
        interval_cost = interval_energy * self.price_per_kwh
        self.current_power_w = total_power_w
        self.energy_kwh += interval_energy
        self.electricity_cost += interval_cost
        self.readings.append(PowerReading(
            time_minute=time_minute,
            total_power_w=total_power_w,
            interval_energy_kwh=interval_energy,
            price_per_kwh=self.price_per_kwh,
            interval_cost=interval_cost,
            cumulative_energy_kwh=self.energy_kwh,
            cumulative_cost=self.electricity_cost,
        ))

    def export_csv(self, path: str | Path) -> None:
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow([
                "time_minute", "total_power_w", "interval_energy_kwh",
                "price_per_kwh", "interval_cost", "cumulative_energy_kwh",
                "cumulative_cost",
            ])
            for reading in self.readings:
                writer.writerow([
                    f"{reading.time_minute:.3f}", f"{reading.total_power_w:.3f}",
                    f"{reading.interval_energy_kwh:.9f}", f"{reading.price_per_kwh:.6f}",
                    f"{reading.interval_cost:.9f}", f"{reading.cumulative_energy_kwh:.9f}",
                    f"{reading.cumulative_cost:.9f}",
                ])
