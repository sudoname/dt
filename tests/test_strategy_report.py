import unittest

from strategy_report import build_report


class StrategyReportTests(unittest.TestCase):
    def test_each_strategy_is_separate_and_unresolved_blocks_complete_pnl(self):
        decisions = [
            {"candidate_id": "SPY:2026-12-01:orb:lightgbm", "strategy": "lightgbm",
             "decision_at": "2026-12-01T15:00:00+00:00", "action": "trade",
             "direction": "call", "model_sha256": "abc"},
            {"candidate_id": "SPY:2026-12-01:orb:logistic_ridge",
             "strategy": "logistic_ridge", "decision_at": "2026-12-01T15:00:00+00:00",
             "action": "abstain", "direction": "abstain", "model_sha256": "def"},
        ]
        audit = {"decisions": [{"candidate_id": decisions[0]["candidate_id"],
            "state": "fill_backed_after_order_fees", "reason": None,
            "pnl_after_fees": 12.5}]}
        report = build_report(decisions, [], audit)
        self.assertEqual(report["strategies"]["lightgbm"][
            "complete_after_fee_pnl"], 12.5)
        self.assertEqual(report["strategies"]["logistic_ridge"][
            "complete_after_fee_pnl"], 0)
        self.assertEqual(len(report["decisions"]), 2)

    def test_fee_unknown_fill_is_never_counted_as_profit(self):
        decision = {"candidate_id": "SPY:2026-12-02:orb:lightgbm",
                    "strategy": "lightgbm", "decision_at": "2026-12-02T15:00:00+00:00",
                    "action": "trade", "direction": "call", "model_sha256": "abc"}
        audit = {"decisions": [{"candidate_id": decision["candidate_id"],
            "state": "fill_backed_fee_unknown", "reason": "order_linked_fee_missing",
            "pnl_after_fees": None}]}
        report = build_report([decision], [], audit)
        self.assertIsNone(report["strategies"]["lightgbm"]["complete_after_fee_pnl"])
        self.assertEqual(report["promotion"], "blocked")


if __name__ == "__main__":
    unittest.main()
