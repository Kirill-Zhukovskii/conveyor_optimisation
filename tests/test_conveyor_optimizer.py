import csv
import importlib.util
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import conveyor_optimizer as optimizer
from conveyor_opt.backlog_csv import load_backlog_csv
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.schedule_csv import apply_optimized_schedule


class ConveyorOptimizerTests(unittest.TestCase):
    def test_current_project_inputs_load(self):
        config, stations, workpieces, prices, beginning, horizon = (
            optimizer.load_inputs(
                ROOT / "config.json", None, ROOT / "backlog.csv", 15, 24
            )
        )
        self.assertEqual([s["power"] for s in stations],
                         [s.power_w for s in config.power_stations])
        self.assertEqual({station["type"] for station in stations}, {1})
        self.assertEqual(len(workpieces), config.number_of_workpieces)
        self.assertEqual({workpiece.type_id for workpiece in workpieces}, {1})
        self.assertEqual({workpiece.energy_wh for workpiece in workpieces}, {100})
        self.assertEqual(len(prices), 96)
        self.assertEqual(horizon, 96)
        self.assertEqual(beginning.strftime("%d/%m/%Y %H:%M"), "18/08/2026 00:00")
        self.assertEqual(config.number_of_workpieces, 75)
        self.assertEqual(prices, [v for v in (0.06, 0.42, 0.04, 0.30,
                                              0.03, 0.38, 0.05, 0.02) for _ in range(12)])

    def test_processing_duration_depends_on_station_power(self):
        self.assertEqual(optimizer.processing_slots(100, 50, 15), 8)
        self.assertEqual(optimizer.processing_slots(100, 200, 15), 2)

    def test_cost_splits_automatic_start_across_price_change(self):
        # 300 W for ten minutes at 0.30 and ten at 0.10.
        self.assertAlmostEqual(optimizer.production_cost(
            100, 300, 5 / 15, 20 / 15, [0.30, 0.10], 15), 0.02)

    @unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools not installed")
    def test_cheap_price_moves_release_instead_of_holding_an_idle_machine(self):
        selected, _ = optimizer.solve_cpsat(
            SimpleNamespace(workpiece_release_interval_minutes=15),
            [Workpiece("piece", 1, 100, deadline=90)],
            [{"id": 1, "type": 1, "power": 400, "capacity": 3, "travel": 1}],
            [1, 1, 1, 0.1, 1, 1], 6, 15, seconds=5, workers=1, relative_gap=0)
        self.assertEqual(selected[0]["departure"], 2)
        self.assertEqual(selected[0]["start"], 3)
        self.assertAlmostEqual(selected[0]["cost"], 0.01)

    @unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools not installed")
    def test_fifo_availability_survives_intervening_job_on_other_station(self):
        selected, _ = optimizer.solve_cpsat(
            SimpleNamespace(workpiece_release_interval_minutes=15),
            [Workpiece(str(i), t, 100, deadline=180) for i, t in enumerate([1, 2, 1])],
            [{"id": 1, "type": 1, "power": 100, "capacity": 1, "travel": 5.1 / 15},
             {"id": 2, "type": 2, "power": 500, "capacity": 1, "travel": 10.2 / 15}],
            [0.2] * 12, 12, 15, seconds=5, workers=1, relative_gap=0)
        self.assertEqual([row["departure"] for row in selected], [0, 1, 2])
        self.assertAlmostEqual(selected[0]["start"] * 15, 5.1)
        self.assertAlmostEqual(selected[1]["start"] * 15, 25.2)
        self.assertAlmostEqual(selected[1]["duration"] * 15, 12)
        self.assertAlmostEqual(selected[2]["start"] * 15, 65.1)

    def test_saved_backlog_contains_assignment_and_departure(self):
        workpieces = [
            Workpiece("first-input", 1, 100, release_time=1),
            Workpiece("second-input", 1, 100, release_time=16),
        ]
        selected = [
            {"job": 0, "station": 0, "departure": 4, "start": 5,
             "duration": 1, "cost": 0.2},
            {"job": 1, "station": 0, "departure": 2, "start": 3,
             "duration": 1, "cost": 0.1},
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "optimized_backlog.csv"
            optimizer.save_outputs(
                workpieces, [{"id": 7}], selected,
                datetime(2026, 8, 18), 15, 96, output,
                Path(directory) / "summary.json", "TEST",
            )
            optimized = load_backlog_csv(output)
            scheduled = apply_optimized_schedule(optimized, output, {7})
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

        self.assertEqual(
            [workpiece.id for workpiece in optimized],
            ["second-input", "first-input"],
        )
        self.assertEqual([workpiece.release_time for workpiece in optimized], [30, 60])
        self.assertEqual([row["production_station"] for row in rows], ["7", "7"])
        self.assertEqual([workpiece.assigned_station_id for workpiece in scheduled], [7, 7])

    @unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools not installed")
    def test_cpsat_assigns_compatible_stations_and_fifo_departures(self):
        config, stations, workpieces, prices, _, horizon = optimizer.load_inputs(
            ROOT / "config.json", None, ROOT / "backlog.csv", 15, 24
        )
        selected, status = optimizer.solve_cpsat(
            config, workpieces[:4], stations, prices, horizon, 15,
            seconds=5, workers=1, relative_gap=0,
        )
        self.assertIn(status, {"FEASIBLE", "OPTIMAL"})
        self.assertEqual(len(selected), 4)
        departures = [choice["departure"] for choice in selected]
        self.assertTrue(all(b >= a + 1 for a, b in zip(departures, departures[1:])))
        for choice in selected:
            workpiece = workpieces[choice["job"]]
            station = stations[choice["station"]]
            self.assertEqual(station["type"], workpiece.type_id)
            self.assertGreaterEqual(
                choice["start"], choice["departure"] + station["travel"]
            )

    @unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools not installed")
    def test_cpsat_preserves_fifo_processing_order_at_each_station(self):
        config = SimpleNamespace(workpiece_release_interval_minutes=15)
        workpieces = [
            Workpiece("earlier", 1, 100, release_time=0, deadline=240),
            Workpiece("later", 1, 100, release_time=15, deadline=240),
        ]
        stations = [{
            "id": 1, "type": 1, "power": 100,
            "capacity": 3, "travel": 1,
        }]
        selected, status = optimizer.solve_cpsat(
            config, workpieces, stations, [0.2] * 16, 16, 15,
            seconds=5, workers=1, relative_gap=0,
        )
        self.assertIn(status, {"FEASIBLE", "OPTIMAL"})
        self.assertEqual(selected[0]["station"], selected[1]["station"])
        self.assertLessEqual(
            selected[0]["start"] + selected[0]["duration"],
            selected[1]["start"],
        )


if __name__ == "__main__":
    unittest.main()
