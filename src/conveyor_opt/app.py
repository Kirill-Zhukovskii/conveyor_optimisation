import argparse
from pathlib import Path

from conveyor_opt.backlog_csv import save_backlog_csv
from conveyor_opt.demo import generate_line
from conveyor_opt.simulation.price_schedule import PriceSchedule
from conveyor_opt.visualisation.pygame_app import PygameApp


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_START_TIME = "18/08/2026 00:00"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and display a conveyor production line")
    parser.add_argument("--workpieces", type=int, default=16,
                        help="number of random workpieces in the initial backlog (default: 16)")
    parser.add_argument("--seed", type=int,
                        help="optional random seed for a repeatable workpiece sequence")
    parser.add_argument("--price-file", type=Path,
                        default=PROJECT_ROOT / "electricity_prices.csv",
                        help="timestamped electricity-price CSV")
    parser.add_argument("--start-time", default=DEFAULT_START_TIME,
                        help="first price timestamp, DD/MM/YYYY HH:MM")
    parser.add_argument("--backlog-file", type=Path,
                        default=PROJECT_ROOT / "backlog.csv",
                        help="CSV output path for the generated initial backlog")
    args = parser.parse_args(argv)
    try:
        price_schedule = PriceSchedule.from_csv(args.price_file, args.start_time)
        engine = generate_line(args.workpieces, args.seed, price_schedule=price_schedule)
        save_backlog_csv(engine.backlog.workpieces, args.backlog_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    PygameApp(engine).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

