import json
import math
import random
from pathlib import Path

from conveyor_opt.domain.simulation_config import SimulationConfig
from conveyor_opt.domain.station_config import StationConfig


def load_config(path: str | Path) -> SimulationConfig:
    config_path = Path(path)
    with config_path.open(encoding="utf-8") as handle:
        raw = json.load(handle)

    try:
        electricity = raw["electricity"]
        station_rows = raw["power_stations"]
        number_of_workpieces = int(raw["number_of_workpieces"])
        raw_seed = raw.get("random_seed")
        random_seed = None if raw_seed is None else int(raw_seed)
        release_interval = float(raw["workpiece_release_interval_minutes"])
        powers = [float(row["power_w"]) for row in station_rows]
        # Both planning and execution must see the same station ratings.
        if raw.get("station_power_seed") is not None:
            random.Random(int(raw["station_power_seed"])).shuffle(powers)
        stations = [
            StationConfig(
                station_id=int(row["station_id"]),
                power_w=power,
                buffer_capacity=int(row["buffer_capacity"]),
                system_type=int(row.get("system_type", 1)),
            )
            for row, power in zip(station_rows, powers)
        ]
        config = SimulationConfig(
            electricity_start=str(electricity["start"]),
            electricity_price_file=str(electricity["price_file"]),
            power_stations=stations,
            number_of_workpieces=number_of_workpieces,
            random_seed=random_seed,
            workpiece_release_interval_minutes=release_interval,
            ot_tolerance_percent=float(raw.get("ot_tolerance_percent", 10)),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"invalid configuration in {config_path}: {error}") from error

    _validate_config(config)
    return config


def resolve_config_path(config_file: str | Path, referenced_path: str | Path) -> Path:
    """Resolve a path from JSON relative to the JSON file itself."""
    referenced = Path(referenced_path)
    if referenced.is_absolute():
        return referenced
    return Path(config_file).resolve().parent / referenced


def _validate_config(config: SimulationConfig) -> None:
    if not math.isfinite(config.ot_tolerance_percent) or config.ot_tolerance_percent <= 0:
        raise ValueError("ot_tolerance_percent must be finite and positive")
    if config.number_of_workpieces < 1:
        raise ValueError("number_of_workpieces must be at least 1")
    if config.workpiece_release_interval_minutes <= 0:
        raise ValueError("workpiece_release_interval_minutes must be positive")
    if not config.power_stations:
        raise ValueError("power_stations cannot be empty")
    station_ids = [station.station_id for station in config.power_stations]
    if len(station_ids) != len(set(station_ids)):
        raise ValueError("power-station IDs must be unique")
    if any(station.power_w <= 0 for station in config.power_stations):
        raise ValueError("power-station power_w must be positive")
    if any(station.buffer_capacity < 1 for station in config.power_stations):
        raise ValueError("power-station buffer_capacity must be at least 1")
    if any(station.system_type < 1 for station in config.power_stations):
        raise ValueError("power-station system_type must be positive")

