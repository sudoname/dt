import unittest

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


if __name__ == "__main__":
    unittest.main()
