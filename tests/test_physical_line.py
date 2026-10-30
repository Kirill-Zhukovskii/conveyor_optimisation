import sys
import csv
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conveyor_opt.backlog_csv import save_backlog_csv
from conveyor_opt.demo import generate_line
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.domain.electricity_price import ElectricityPrice
from conveyor_opt.control.routing_controller import RoutingController
from conveyor_opt.plant.conveyor import CONVEYOR_HEIGHT, CONVEYOR_WIDTH, WORKPIECE_GAP, WORKPIECE_SIZE, Conveyor
from conveyor_opt.plant.power_station import QUEUE_HEIGHT, QUEUE_WIDTH
from conveyor_opt.plant.sorting_station import SORTER_SIZE
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.simulation.power_meter import PowerMeter
from conveyor_opt.simulation.price_schedule import PriceSchedule


class PhysicalLineTests(unittest.TestCase):
    def test_requested_dimensions(self):
        self.assertEqual((WORKPIECE_SIZE, WORKPIECE_SIZE), (10, 10))
        self.assertEqual((CONVEYOR_WIDTH, CONVEYOR_HEIGHT), (100, 20))
        self.assertEqual(SORTER_SIZE, 20)
        self.assertEqual((QUEUE_WIDTH, QUEUE_HEIGHT), (20, 40))

    def test_baseline_controller_routes_by_type(self):
        controller = RoutingController(2, 2, RoutingMode.BASELINE)
        local = controller.decide(SensorState(2, 2, False, False, False))
        onward = controller.decide(SensorState(2, 4, False, False, False))
        self.assertEqual(local, ActuatorCommand(piston_push=True))
        self.assertEqual(onward, ActuatorCommand(conveyor_move=True))

    def test_controller_uses_local_system_when_downstream_is_blocked(self):
        controller = RoutingController(2, 2)
        self.assertEqual(
            controller.decide(SensorState(2, 4, False, True, False)),
            ActuatorCommand(piston_push=True),
        )

    def test_matching_workpiece_forwards_when_local_system_is_full(self):
        controller = RoutingController(2, 2)
        command = controller.decide(SensorState(2, 2, True, False, False))
        self.assertEqual(command, ActuatorCommand(conveyor_move=True))

    def test_matching_workpiece_waits_when_local_and_next_system_are_full(self):
        controller = RoutingController(2, 2)
        command = controller.decide(SensorState(2, 2, True, True, False))
        self.assertEqual(command, ActuatorCommand())

    def test_last_station_never_forwards_when_full(self):
        controller = RoutingController(4, 4)
        command = controller.decide(SensorState(4, 4, True, False, True))
        self.assertEqual(command, ActuatorCommand())

    def test_conveyor_preserves_spacing(self):
        conveyor = Conveyor()
        first = Workpiece("a", 1, 100)
        second = Workpiece("b", 1, 100)
        self.assertTrue(conveyor.add_workpiece(first))
        conveyor.update(1, True)
        self.assertTrue(conveyor.add_workpiece(second))
        for _ in range(100):
            conveyor.update(0.05, False)
        positions = sorted((item.x for item in conveyor.items), reverse=True)
        self.assertGreaterEqual(positions[0] - positions[1], WORKPIECE_SIZE + WORKPIECE_GAP)

    def test_all_types_reach_their_station(self):
        configs = [StationConfig(i, 600, 3) for i in range(1, 5)]
        workpieces = [Workpiece(f"w{i}", i, 10) for i in range(1, 5)]
        engine = BaselinePhysicalEngine(configs, workpieces)
        for _ in range(4000):
            engine.step(0.05)
            if engine.is_finished():
                break
        self.assertTrue(engine.is_finished())
        finished_by_station = {
            station.config.station_id: [wp.type_id for wp in station.power_station.completed]
            for station in engine.stations
        }
        self.assertEqual(finished_by_station, {1: [1], 2: [2], 3: [3], 4: [4]})

    def test_backlog_is_visible_initially_and_feeds_over_time(self):
        engine = generate_line(16, seed=7)
        self.assertEqual(len(engine.backlog.workpieces), 16)
        engine.step(0.5)
        self.assertEqual(len(engine.backlog.workpieces), 16)
        engine.step(0.5)
        self.assertEqual(len(engine.backlog.workpieces), 15)
        engine.step(2.0)
        self.assertEqual(len(engine.backlog.workpieces), 15)
        engine.step(10.1)
        self.assertEqual(len(engine.backlog.workpieces), 14)

    def test_generate_line_uses_requested_random_workpiece_count(self):
        first = generate_line(23, seed=123)
        second = generate_line(23, seed=123)
        self.assertEqual(len(first.backlog.workpieces), 23)
        self.assertEqual(
            [wp.type_id for wp in first.backlog.workpieces],
            [wp.type_id for wp in second.backlog.workpieces],
        )
        self.assertTrue(all(wp.type_id in range(1, 5) for wp in first.backlog.workpieces))

    def test_generate_line_rejects_empty_line(self):
        with self.assertRaises(ValueError):
            generate_line(0)

    def test_power_meter_calculates_energy_and_cost(self):
        meter = PowerMeter(price_per_kwh=0.20)
        meter.record(time_minute=0, dt_minutes=60, total_power_w=1000)
        self.assertEqual(meter.current_power_w, 1000)
        self.assertAlmostEqual(meter.energy_kwh, 1.0)
        self.assertAlmostEqual(meter.electricity_cost, 0.20)

    def test_whole_system_power_is_sum_of_active_stations(self):
        configs = [StationConfig(1, 50, 3), StationConfig(2, 100, 3)]
        engine = BaselinePhysicalEngine(configs, [], electricity_price_per_kwh=0.25)
        engine.stations[0].power_station.accept(Workpiece("a", 1, 100))
        engine.stations[1].power_station.accept(Workpiece("b", 2, 100))
        engine.step(1.0)
        self.assertEqual(engine.power_meter.current_power_w, 150)
        self.assertAlmostEqual(engine.power_meter.energy_kwh, 0.0025)
        self.assertAlmostEqual(engine.power_meter.electricity_cost, 0.000625)

    def test_price_schedule_changes_cost_over_time(self):
        schedule = PriceSchedule([
            ElectricityPrice(0, 0.10),
            ElectricityPrice(30, 0.30),
        ])
        meter = PowerMeter(price_schedule=schedule)
        meter.record(time_minute=0, dt_minutes=30, total_power_w=1000)
        meter.record(time_minute=30, dt_minutes=30, total_power_w=1000)
        self.assertAlmostEqual(meter.energy_kwh, 1.0)
        self.assertAlmostEqual(meter.electricity_cost, 0.20)
        self.assertEqual([reading.price_per_kwh for reading in meter.readings], [0.10, 0.30])

    def test_price_schedule_loads_project_csv(self):
        price_file = Path(__file__).resolve().parents[1] / "data" / "electricity_prices.csv"
        schedule = PriceSchedule.from_csv(price_file)
        self.assertEqual(schedule.get_price(0), 0.20)
        self.assertEqual(schedule.get_price(75), 0.32)

    def test_timestamp_prices_start_at_requested_datetime(self):
        price_file = Path(__file__).resolve().parents[1] / "electricity_prices.csv"
        schedule = PriceSchedule.from_csv(price_file, "18/08/2026 00:00")
        self.assertAlmostEqual(schedule.get_price(0), 0.01209)
        self.assertAlmostEqual(schedule.get_price(15), 0.01375)
        self.assertEqual(schedule.prices[1].start_minute, 15)
        self.assertEqual(schedule.display_unit, "c/kWh")
        self.assertEqual(schedule.display_multiplier, 100)

    def test_initial_backlog_is_saved_in_fifo_order(self):
        engine = generate_line(3, seed=42)
        expected_ids = [workpiece.id for workpiece in engine.backlog.workpieces]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "backlog.csv"
            save_backlog_csv(engine.backlog.workpieces, output)
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual([row["workpiece_id"] for row in rows], expected_ids)
        self.assertEqual([row["backlog_position"] for row in rows], ["1", "2", "3"])
        self.assertTrue(all(row["status"] == "backlog" for row in rows))


if __name__ == "__main__":
    unittest.main()

