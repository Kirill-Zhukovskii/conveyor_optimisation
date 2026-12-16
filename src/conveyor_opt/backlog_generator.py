import argparse
import random
from pathlib import Path

from conveyor_opt.backlog_csv import save_backlog_csv
from conveyor_opt.config_loader import load_config
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine


WORKPIECE_TYPE = 1
ENERGY_OPTIONS_WH = (100, 100, 100, 100)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def generate_backlog(number_of_workpieces: int, seed: int | None,
                     release_interval_minutes: float) -> list[Workpiece]:
    if number_of_workpieces < 1:
        raise ValueError("number_of_workpieces must be at least 1")
    if release_interval_minutes <= 0:
        raise ValueError("release_interval_minutes must be positive")
    generator = random.Random(seed)
    workpieces = []
    for index in range(1, number_of_workpieces + 1):
        energy_wh = generator.choice(ENERGY_OPTIONS_WH)
        release_time = (
            BaselinePhysicalEngine.INITIAL_FEED_DELAY_MINUTES
            + (index - 1) * release_interval_minutes
        )
        workpieces.append(Workpiece(
            f"WP{index:03d}", WORKPIECE_TYPE, energy_wh,
            release_time=release_time,
        ))
    return workpieces


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a random conveyor backlog CSV")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.json")
    parser.add_argument("--workpieces", type=int, help="override configured workpiece count")
    parser.add_argument("--seed", type=int, help="override configured random seed")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "backlog.csv")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        count = args.workpieces if args.workpieces is not None else config.number_of_workpieces
        seed = args.seed if args.seed is not None else config.random_seed
        workpieces = generate_backlog(
            count, seed, config.workpiece_release_interval_minutes
        )
        save_backlog_csv(workpieces, args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Saved {len(workpieces)} workpieces to {args.output}")
    return 0

