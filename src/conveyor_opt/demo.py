from conveyor_opt.backlog_generator import generate_backlog
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.simulation.price_schedule import PriceSchedule


def generate_line(number_of_workpieces: int, seed: int | None = None,
                  electricity_price_per_kwh: float = 0.20,
                  price_schedule: PriceSchedule | None = None,
                  station_configs: list[StationConfig] | None = None,
                  workpiece_release_interval_minutes: float = BaselinePhysicalEngine.FEED_INTERVAL_MINUTES,
                  ) -> BaselinePhysicalEngine:
    """Generate a four-station line with a random FIFO workpiece backlog."""
    if number_of_workpieces < 1:
        raise ValueError("number_of_workpieces must be at least 1")

    stations = station_configs or [
        StationConfig(1, 50, 3), StationConfig(2, 100, 3),
        StationConfig(3, 150, 3), StationConfig(4, 200, 3),
    ]
    workpieces = generate_backlog(
        number_of_workpieces, seed, workpiece_release_interval_minutes
    )
    return create_line(
        workpieces, stations, electricity_price_per_kwh, price_schedule,
        workpiece_release_interval_minutes,
    )


def create_line(workpieces: list[Workpiece], stations: list[StationConfig],
                electricity_price_per_kwh: float = 0.20,
                price_schedule: PriceSchedule | None = None,
                workpiece_release_interval_minutes: float = BaselinePhysicalEngine.FEED_INTERVAL_MINUTES,
                routing_mode: RoutingMode = RoutingMode.BASELINE,
                ) -> BaselinePhysicalEngine:
    """Create the physical line from an already generated backlog."""
    return BaselinePhysicalEngine(
        stations, workpieces, electricity_price_per_kwh, price_schedule,
        workpiece_release_interval_minutes, routing_mode,
    )

