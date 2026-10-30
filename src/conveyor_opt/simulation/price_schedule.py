import csv
from datetime import datetime
from pathlib import Path

from conveyor_opt.domain.electricity_price import ElectricityPrice


class PriceSchedule:
    TIMESTAMP_FORMAT = "%d/%m/%Y %H:%M"

    def __init__(self, prices: list[ElectricityPrice], *,
                 display_unit: str = "currency/kWh",
                 display_multiplier: float = 1.0,
                 source_start: datetime | None = None) -> None:
        if not prices:
            raise ValueError("electricity price schedule cannot be empty")
        self.prices = sorted(prices, key=lambda price: price.start_minute)
        if self.prices[0].start_minute != 0:
            raise ValueError("electricity price schedule must start at minute 0")
        if any(price.start_minute < 0 for price in self.prices):
            raise ValueError("electricity schedule start times cannot be negative")
        if len({price.start_minute for price in self.prices}) != len(self.prices):
            raise ValueError("electricity price start times must be unique")
        self.display_unit = display_unit
        self.display_multiplier = display_multiplier
        self.source_start = source_start

    @classmethod
    def from_csv(cls, path: str | Path,
                 start_datetime: datetime | str | None = None) -> "PriceSchedule":
        with Path(path).open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            fields = set(reader.fieldnames or [])
            if {"start_minute", "price_per_kwh"}.issubset(fields):
                prices = [
                    ElectricityPrice(float(row["start_minute"]), float(row["price_per_kwh"]))
                    for row in reader
                ]
                return cls(prices)
            if {"timestamp", "c/kWh"}.issubset(fields):
                return cls._from_timestamp_rows(reader, start_datetime)
        raise ValueError(
            "price CSV requires either start_minute,price_per_kwh or timestamp,c/kWh columns"
        )

    @classmethod
    def _from_timestamp_rows(cls, rows, start_datetime: datetime | str | None) -> "PriceSchedule":
        if start_datetime is None:
            raise ValueError("a start datetime is required for timestamp electricity prices")
        if isinstance(start_datetime, str):
            try:
                start_datetime = datetime.strptime(start_datetime, cls.TIMESTAMP_FORMAT)
            except ValueError as error:
                raise ValueError("start datetime must use DD/MM/YYYY HH:MM") from error

        prices: list[ElectricityPrice] = []
        for row in rows:
            timestamp = datetime.strptime(row["timestamp"].strip(), cls.TIMESTAMP_FORMAT)
            if timestamp < start_datetime:
                continue
            relative_minute = (timestamp - start_datetime).total_seconds() / 60.0
            # Source values are cents/kWh; costs use the major currency unit/kWh.
            price_per_kwh = float(row["c/kWh"]) / 100.0
            prices.append(ElectricityPrice(relative_minute, price_per_kwh))
        if not prices or prices[0].start_minute != 0:
            raise ValueError(f"price CSV has no entry at {start_datetime:%d/%m/%Y %H:%M}")
        return cls(
            prices,
            display_unit="c/kWh",
            display_multiplier=100.0,
            source_start=start_datetime,
        )

    @classmethod
    def constant(cls, price_per_kwh: float) -> "PriceSchedule":
        return cls([ElectricityPrice(0, price_per_kwh)])

    def get_price(self, minute: float) -> float:
        active_price = self.prices[0].price_per_kwh
        for price in self.prices:
            if price.start_minute > minute:
                break
            active_price = price.price_per_kwh
        return active_price

