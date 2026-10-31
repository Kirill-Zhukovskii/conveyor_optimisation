import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import conveyor_csv_optimizer as optimizer


ROOT = Path(__file__).resolve().parents[1]


class CsvOptimizerTests(unittest.TestCase):
    def test_price_scaling_stays_inside_cp_sat_integer_domain(self):
        config = optimizer.load_config(ROOT / "config.json")
        prices, scale = optimizer.load_prices(
            config["price_file"], config["start"], 1440
        )
        self.assertEqual(scale, 100_000)
        duration = 120
        largest_lookup = max(
            50 * sum(prices[start:start + duration])
            for start in range(1440 - duration + 1)
        )
        self.assertLess(largest_lookup, optimizer.CP_SAT_INT_MAX)

    @unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools is not installed")
    def test_single_job_model_solves(self):
        config = optimizer.load_config(ROOT / "config.json")
        prices, scale = optimizer.load_prices(
            config["price_file"], config["start"], 1440
        )
        row = {
            "backlog_position": "1", "workpiece_id": "test", "type_id": "1",
            "energy_wh": "100", "release_time": "1", "deadline": "1440",
            "status": "backlog",
        }
        job = optimizer.Job(row, "test", 100, 1, 1440)
        results, _, status = optimizer.solve(
            [job], prices, config["powers"], config["interval"], 8,
            config["capacities"], config["station_ids"], 5.0, scale,
        )
        self.assertIn(status, {"OPTIMAL", "FEASIBLE"})
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
