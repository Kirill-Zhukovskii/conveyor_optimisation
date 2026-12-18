import sys
import json
import csv
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conveyor_opt.backlog_csv import load_backlog_csv, save_backlog_csv
from conveyor_opt.backlog_generator import generate_backlog
from conveyor_opt.config_loader import load_config, resolve_config_path
from conveyor_opt.demo import generate_line
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.domain.electricity_price import ElectricityPrice
from conveyor_opt.control.routing_controller import RoutingController
from conveyor_opt.plant.conveyor import CONVEYOR_HEIGHT, CONVEYOR_WIDTH, WORKPIECE_GAP, WORKPIECE_SIZE, Conveyor
from conveyor_opt.plant.power_station import PowerStation, QUEUE_HEIGHT, QUEUE_WIDTH
from conveyor_opt.plant.sorting_station import SORTER_SIZE
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.simulation.power_meter import PowerMeter
from conveyor_opt.simulation.price_schedule import PriceSchedule
from conveyor_opt.schedule_csv import apply_optimized_schedule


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

    def test_optimized_controller_routes_only_to_assigned_station(self):
        first = RoutingController(1, 1, RoutingMode.OPTIMIZED)
        assigned = RoutingController(2, 1, RoutingMode.OPTIMIZED)
        state = SensorState(1, 1, False, False, False)
        self.assertEqual(
            first.decide(state, assigned_station_id=2),
            ActuatorCommand(conveyor_move=True),
        )
        self.assertEqual(
            assigned.decide(
                SensorState(2, 1, False, False, False),
                assigned_station_id=2,
            ),
            ActuatorCommand(piston_push=True),
        )

    def test_optimized_controller_waits_instead_of_using_wrong_station(self):
        controller = RoutingController(1, 1, RoutingMode.OPTIMIZED)
        command = controller.decide(
            SensorState(1, 1, False, True, False), assigned_station_id=2
        )
        self.assertEqual(command, ActuatorCommand())

    def test_explicit_destinations_use_the_same_routing_in_both_modes(self):
        cases = [
            # Destination, local full, downstream blocked, expected command.
            (2, False, False, ActuatorCommand(conveyor_move=True)),
            (2, False, True, ActuatorCommand()),
            (1, False, False, ActuatorCommand(piston_push=True)),
            (1, True, False, ActuatorCommand()),
        ]
        for mode in (RoutingMode.BASELINE, RoutingMode.OPTIMIZED):
            controller = RoutingController(1, 1, mode)
            for destination, full, blocked, expected in cases:
                with self.subTest(mode=mode, destination=destination, full=full, blocked=blocked):
                    state = SensorState(1, 1, full, blocked, False)
                    self.assertEqual(controller.decide(state, destination), expected)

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
        configs = [StationConfig(i, 600, 3, system_type=i) for i in range(1, 5)]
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
        engine = generate_line(16, seed=7, workpiece_release_interval_minutes=4)
        self.assertEqual(len(engine.backlog.workpieces), 16)
        engine.step(0.5)
        self.assertEqual(len(engine.backlog.workpieces), 16)
        engine.step(0.5)
        self.assertEqual(len(engine.backlog.workpieces), 15)
        engine.step(2.0)
        self.assertEqual(len(engine.backlog.workpieces), 15)
        engine.step(2.1)
        self.assertEqual(len(engine.backlog.workpieces), 14)

    def test_generate_line_uses_requested_count_and_demo_energy(self):
        first = generate_line(23, seed=123)
        second = generate_line(23, seed=123)
        self.assertEqual(len(first.backlog.workpieces), 23)
        self.assertEqual(
            [wp.type_id for wp in first.backlog.workpieces],
            [wp.type_id for wp in second.backlog.workpieces],
        )
        self.assertTrue(all(wp.type_id == 1 for wp in first.backlog.workpieces))
        self.assertEqual(
            [wp.energy_wh for wp in first.backlog.workpieces],
            [wp.energy_wh for wp in second.backlog.workpieces],
        )
        self.assertEqual({wp.energy_wh for wp in first.backlog.workpieces}, {100})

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
        engine = generate_line(3, seed=42, workpiece_release_interval_minutes=4)
        expected_ids = [workpiece.id for workpiece in engine.backlog.workpieces]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "backlog.csv"
            save_backlog_csv(engine.backlog.workpieces, output)
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual([row["workpiece_id"] for row in rows], expected_ids)
        self.assertEqual([row["backlog_position"] for row in rows], ["1", "2", "3"])
        self.assertEqual([row["release_time"] for row in rows], ["1.0", "5.0", "9.0"])
        self.assertTrue(all(row["status"] == "backlog" for row in rows))

    def test_backlog_csv_round_trip(self):
        original = generate_backlog(4, seed=99, release_interval_minutes=7.0)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "backlog.csv"
            save_backlog_csv(original, output)
            loaded = load_backlog_csv(output)
        self.assertEqual(loaded, original)

    def test_json_configuration_loads_line_parameters(self):
        config_file = Path(__file__).resolve().parents[1] / "config.json"
        config = load_config(config_file)
        self.assertEqual(config.electricity_start, "18/08/2026 00:00")
        self.assertEqual(config.number_of_workpieces, 75)
        self.assertEqual(config.ot_tolerance_percent, 10)
        self.assertEqual(config.random_seed, 123)
        settings = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual(config.workpiece_release_interval_minutes,
                         settings["workpiece_release_interval_minutes"])
        self.assertEqual([station.power_w for station in config.power_stations],
                         [station["power_w"] for station in settings["power_stations"]])
        self.assertEqual([station.system_type for station in config.power_stations],
                         [1, 1, 1, 1, 1])
        self.assertEqual(resolve_config_path(config_file, config.electricity_price_file),
                         config_file.parent / "data" / "demo_prices.csv")

    def test_seeded_power_shuffle_is_repeatable_and_keeps_station_ids(self):
        source = Path(__file__).resolve().parents[1] / "config.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        data["station_power_seed"] = 42
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            first = load_config(path).power_stations
            self.assertEqual(first, load_config(path).power_stations)
        self.assertEqual([s.station_id for s in first], [1, 2, 3, 4, 5])
        self.assertNotEqual(first, load_config(source).power_stations)
        self.assertCountEqual([s.power_w for s in first],
                              [row["power_w"] for row in data["power_stations"]])

    def test_configured_workpiece_release_interval_is_used(self):
        engine = generate_line(3, seed=1, workpiece_release_interval_minutes=5.0)
        self.assertEqual([wp.release_time for wp in engine.backlog.workpieces],
                         [1.0, 6.0, 11.0])
        self.assertEqual(engine.feed_interval_minutes, 5.0)

    def test_same_type_can_have_different_energy_and_duration(self):
        station = PowerStation(StationConfig(1, 100, 3))
        first = Workpiece("low", 1, 100)
        second = Workpiece("high", 1, 200)
        station.accept(first)
        station.start_if_possible()
        self.assertEqual(station.remaining_minutes, 60)
        station.update(60)
        station.accept(second)
        station.start_if_possible()
        self.assertEqual(station.remaining_minutes, 120)

    def test_optimized_schedule_preserves_type_energy_and_sets_destination(self):
        workpiece = Workpiece("WP001", 1, 175, release_time=1)
        with tempfile.TemporaryDirectory() as directory:
            schedule = Path(directory) / "schedule.csv"
            schedule.write_text(
                "backlog_position,workpiece_id,type_id,energy_wh,planned_feed_time,"
                "production_station,production_start\n"
                "1,WP001,1,175,30,3,45\n",
                encoding="utf-8",
            )
            result = apply_optimized_schedule([workpiece], schedule, {1, 2, 3, 4})
        self.assertEqual(result[0].type_id, 1)
        self.assertEqual(result[0].energy_wh, 175)
        self.assertEqual(result[0].assigned_station_id, 3)
        self.assertEqual(result[0].release_time, 30)
        self.assertEqual(result[0].planned_start_time, 45)
        command = RoutingController(3, 3, RoutingMode.OPTIMIZED).decide(
            SensorState(3, 1, False, False, False), assigned_station_id=3
        )
        self.assertEqual(command, ActuatorCommand(piston_push=True))

    def test_optimized_engine_executes_station_assignments(self):
        configs = [
            StationConfig(1, 600, 3, system_type=1),
            StationConfig(2, 600, 3, system_type=1),
        ]
        workpieces = [
            Workpiece("to-two", 1, 10, release_time=1, assigned_station_id=2),
            Workpiece("to-one", 1, 10, release_time=2, assigned_station_id=1),
        ]
        engine = BaselinePhysicalEngine(
            configs, workpieces, feed_interval_minutes=1,
            routing_mode=RoutingMode.OPTIMIZED,
        )
        for _ in range(3000):
            engine.step(0.05)
            if engine.is_finished():
                break
        self.assertTrue(engine.is_finished())
        self.assertEqual(
            [workpiece.id for workpiece in engine.stations[0].power_station.completed],
            ["to-one"],
        )
        self.assertEqual(
            [workpiece.id for workpiece in engine.stations[1].power_station.completed],
            ["to-two"],
        )

    def test_power_station_ignores_start_forecast_and_serves_fifo(self):
        station = PowerStation(StationConfig(1, 100, 3))
        workpiece = Workpiece("planned", 1, 100, planned_start_time=45)
        station.accept(workpiece)
        following = Workpiece("next", 1, 100, planned_start_time=200)
        station.accept(following)
        self.assertIs(station.start_if_possible(current_time=0), workpiece)
        self.assertIsNone(station.start_if_possible(current_time=1))
        station.update(60)
        self.assertIs(station.start_if_possible(current_time=60), following)
        self.assertEqual(workpiece.planned_start_time, 45)

    def test_optimized_execution_needs_no_start_column(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            path.write_text(
                "backlog_position,workpiece_id,type_id,planned_feed_time,production_station\n"
                "1,first,1,15,1\n2,second,1,30,1\n", encoding="utf-8")
            pieces = apply_optimized_schedule(
                [Workpiece("first", 1, 100), Workpiece("second", 1, 100)], path, {1})
        line = BaselinePhysicalEngine([StationConfig(1, 300)], pieces,
                                      routing_mode=RoutingMode.OPTIMIZED)
        line.step(70)
        timestamps = {(e.workpiece_id, e.kind): e.time for e in line.events.events}
        self.assertEqual(timestamps["first", "production_start"], 20.1)
        self.assertEqual(timestamps["first", "piston_transfer"], 20.1)
        self.assertEqual(timestamps["second", "piston_transfer"], 35.1)
        self.assertEqual(timestamps["second", "production_start"], 40.1)
        self.assertEqual(timestamps["first", "production_finish"], 40.1)

    def test_type_one_workpieces_fill_first_station_then_overflow(self):
        configs = [
            StationConfig(1, 1, 1, system_type=1),
            StationConfig(2, 1, 1, system_type=1),
        ]
        workpieces = [
            Workpiece(f"w{index}", 1, 100, release_time=float(index))
            for index in range(1, 4)
        ]
        engine = BaselinePhysicalEngine(configs, workpieces, feed_interval_minutes=1)
        engine.step(30)
        first, second = engine.stations
        self.assertIsNotNone(first.power_station.current)
        self.assertEqual(len(first.power_station.queue), 1)
        self.assertIsNotNone(second.power_station.current)
        self.assertTrue(all(
            workpiece.type_id == 1
            for workpiece in [
                first.power_station.current,
                *first.power_station.queue,
                second.power_station.current,
            ]
        ))


if __name__ == "__main__":
    unittest.main()

