import argparse
from pathlib import Path

from conveyor_opt.backlog_csv import load_backlog_csv
from conveyor_opt.config_loader import load_config, resolve_config_path
from conveyor_opt.demo import create_line
from conveyor_opt.schedule_csv import apply_optimized_schedule
from conveyor_opt.simulation.price_schedule import PriceSchedule
from conveyor_opt.visualisation.pygame_app import PygameApp


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and display a conveyor production line")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.json",
                        help="JSON configuration file")
    parser.add_argument("--price-file", type=Path,
                        help="override the configured electricity-price CSV")
    parser.add_argument("--start-time",
                        help="override the configured start, DD/MM/YYYY HH:MM")
    parser.add_argument("--backlog-file", type=Path,
                        default=PROJECT_ROOT / "backlog.csv",
                        help="CSV input path containing the initial backlog")
    parser.add_argument("--schedule-file", type=Path,
                        help="optional optimized schedule CSV to execute")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        price_file = (args.price_file if args.price_file is not None
                      else resolve_config_path(args.config, config.electricity_price_file))
        start_time = args.start_time or config.electricity_start
        price_schedule = PriceSchedule.from_csv(price_file, start_time)
        workpieces = load_backlog_csv(args.backlog_file)
        if args.schedule_file is not None:
            workpieces = apply_optimized_schedule(
                workpieces,
                args.schedule_file,
                {station.station_id for station in config.power_stations},
            )
        engine = create_line(
            workpieces,
            config.power_stations,
            price_schedule=price_schedule,
            workpiece_release_interval_minutes=(
                config.workpiece_release_interval_minutes
            ),
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    PygameApp(engine).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

