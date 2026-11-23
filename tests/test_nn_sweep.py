import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nn_forecast import NeuralForecast, train
from nn_sweep import summarize
from tests.test_paper_service import NOW, bars


class SweepTests(unittest.TestCase):
    def test_30_minute_artifact_is_loadable_without_changing_the_paper_model(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "30m.json"
            report = Path(directory) / "30m-report.json"
            result = train("data/spy_1min.csv", model, report,
                           horizon=30, neutral_bps=5)
            forecast = NeuralForecast(model).predict(bars(), NOW,
                "2026-11-23T14:50:00+00:00")
            self.assertEqual((forecast["horizon_minutes"], forecast["neutral_bps"]),
                             (30, 5))
            self.assertEqual(result["orb_holdout_sessions"], 48)
            summary = summarize(result)
            self.assertEqual(summary["selected"] + summary["abstained"], 48)
            self.assertLessEqual(summary["neural_correct"], summary["selected"])

    def test_unsupported_threshold_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "prespecified"):
                train("data/spy_1min.csv", Path(directory) / "bad.json",
                      Path(directory) / "report.json", horizon=30, neutral_bps=500)


if __name__ == "__main__":
    unittest.main()
