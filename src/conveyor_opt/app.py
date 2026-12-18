import argparse
import asyncio
import csv
from pathlib import Path
from urllib.parse import urlparse

from conveyor_opt.backlog_csv import load_backlog_csv
from conveyor_opt.config_loader import load_config, resolve_config_path
from conveyor_opt.control.opcua_controller import OpcUaController
from conveyor_opt.demo import create_line
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.opcua_server import DEFAULT_ENDPOINT, OpcUaServer
from conveyor_opt.schedule_csv import apply_optimized_schedule
from conveyor_opt.simulation.price_schedule import PriceSchedule
from conveyor_opt.visualisation.pygame_app import PygameApp
from conveyor_opt.visualisation.start_menu import StartMenu


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def detect_routing_mode(path: Path) -> RoutingMode:
    with path.open(newline="", encoding="utf-8") as handle:
        columns = set(next(csv.reader(handle), []))
    if "production_station" in columns or "planned_feed_time" in columns:
        return RoutingMode.OPTIMIZED
    return RoutingMode.BASELINE


def build_engine(config_file: Path, backlog_file: Path, *, external=False,
                 mode=None, schedule_file=None, price_file=None, start_time=None):
    config = load_config(config_file)
    prices = PriceSchedule.from_csv(
        price_file or resolve_config_path(config_file, config.electricity_price_file),
        start_time or config.electricity_start,
    )
    workpieces = load_backlog_csv(backlog_file)
    if mode:
        routing_mode = RoutingMode(mode)
    elif schedule_file:
        routing_mode = RoutingMode.OPTIMIZED
    else:
        routing_mode = detect_routing_mode(backlog_file)
    if routing_mode == RoutingMode.BASELINE and schedule_file is not None:
        raise ValueError("--schedule-file cannot be combined with --mode baseline")
    if routing_mode == RoutingMode.OPTIMIZED:
        workpieces = apply_optimized_schedule(
            workpieces, schedule_file or backlog_file,
            {station.station_id for station in config.power_stations},
        )
    return create_line(
        workpieces, config.power_stations, price_schedule=prices,
        workpiece_release_interval_minutes=config.workpiece_release_interval_minutes,
        routing_mode=routing_mode, ot_tolerance_percent=config.ot_tolerance_percent,
        controller_factory=OpcUaController if external else None,
    )


async def run_session(args, backlog_file, external):
    engine = build_engine(args.config, backlog_file, external=external, mode=args.mode,
                          schedule_file=args.schedule_file, price_file=args.price_file,
                          start_time=args.start_time)
    if not external:
        return await PygameApp(engine).run()
    address = urlparse(args.endpoint)
    if address.scheme != "opc.tcp" or not address.hostname or not address.port:
        raise ValueError("Provide an OPC UA endpoint such as " + DEFAULT_ENDPOINT)
    server = OpcUaServer(args.endpoint)
    app = PygameApp(engine, server=server)
    async with server.serve(engine, paused=app.paused):
        print(f"OPC UA server listening at {args.endpoint} (namespace {server.namespace})")
        return await app.run()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the conveyor simulator or open the startup menu")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.json")
    parser.add_argument("--price-file", type=Path)
    parser.add_argument("--start-time", help="DD/MM/YYYY HH:MM")
    parser.add_argument("--backlog-file", type=Path)
    parser.add_argument("--mode", choices=[mode.value for mode in RoutingMode])
    parser.add_argument("--schedule-file", type=Path)
    parser.add_argument("--controller", choices=["builtin", "opcua"], help="skip the menu")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="OPC UA server endpoint")
    args = parser.parse_args(argv)
    direct = any((args.controller, args.mode, args.backlog_file, args.schedule_file))
    menu = StartMenu(PROJECT_ROOT, args.endpoint)
    while direct or menu.choose():
        path = (args.backlog_file or PROJECT_ROOT / "backlog.csv") if direct else menu.backlog
        external = args.controller == "opcua" if direct else menu.external
        try:
            back = asyncio.run(run_session(args, path, external))
            if direct or not back:
                break
        except (OSError, ValueError, RuntimeError, ImportError, csv.Error) as exc:
            if direct:
                parser.error(str(exc))
            menu.error = str(exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
