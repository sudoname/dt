import tempfile
import unittest
from pathlib import Path

from breakout_benchmark import benchmark, samples
from nn_forecast import NeuralForecast


class BreakoutBenchmarkTests(unittest.TestCase):
    def test_one_example_per_breakout_day_and_no_paper_model_promotion(self):
        rows = samples("data/spy_1min.csv")
        self.assertEqual(len(rows), len({r["day"] for r in rows}))
        self.assertEqual(len([r for r in rows if r["day"].startswith("2026")]), 48)
        frozen = NeuralForecast().sha256
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = benchmark("data/spy_1min.csv", root / "report.json",
                               root / "research_models")
            self.assertEqual(report["cohorts"]["train"]["sessions"], 195)
            self.assertEqual(report["cohorts"]["holdout"]["sessions"], 48)
            self.assertEqual(set(report["models"]), {"breakout_mlp", "logistic_ridge"})
            self.assertTrue(report["holdout_inspected"])
            self.assertTrue(report["promotion"].startswith("blocked"))
            self.assertEqual(NeuralForecast().sha256, frozen)


if __name__ == "__main__":
    unittest.main()
