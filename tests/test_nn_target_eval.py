import unittest
import tempfile
from pathlib import Path

from nn_forecast import DEFAULT_MODEL, NeuralForecast
from nn_target_eval import evaluate


class TargetEvalTests(unittest.TestCase):
    def test_retrospective_target_gate_keeps_production_model_frozen(self):
        report = evaluate("data/spy_1min.csv")
        self.assertEqual(report["breakout_sessions"], 48)
        self.assertEqual(report["selected"] + report["abstained"], 48)
        self.assertEqual(report["model_sha256"],
                         "92542785c65c8f63eb0cd2281c3a5308260585347657c0b05918dbacb3484fda")
        self.assertLessEqual(report["targets_touched_by_ohlc_within_60m"],
                             report["selected"])
        self.assertEqual(report["promotion"].split(";")[0], "blocked")

    def test_model_identity_is_same_with_windows_line_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "model.json"
            copy.write_bytes(DEFAULT_MODEL.read_bytes().replace(b"\r\n", b"\n")
                             .replace(b"\n", b"\r\n"))
            self.assertEqual(NeuralForecast(copy).sha256,
                             NeuralForecast(DEFAULT_MODEL).sha256)


if __name__ == "__main__":
    unittest.main()
