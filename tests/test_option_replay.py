import unittest
from datetime import datetime, timedelta, timezone

from option_replay import replay


class ReplayTests(unittest.TestCase):
    def test_stop_overshoot_and_unfilled_limit_counted_separately(self):
        base = datetime(2026, 11, 23, 15, tzinfo=timezone.utc)
        symbol = "SPY261125C00101000"
        rows = []
        for i in range(10):
            at = base + timedelta(seconds=15 * i)
            bid = 1.35 if i == 2 else 1.08 if i >= 3 else 1.12
            rows.append({"kind": "option_chain_quote", "observed_at": at.isoformat(),
                         "payload": {"contract": {"symbol": symbol}, "quality": "fresh",
                         "snapshot": {"latestQuote": {"bp": bid, "ap": 1.40 if i == 2 else 1.20}}}})
        args = {"created_at": base.isoformat(), "exit_until": (base + timedelta(minutes=1)).isoformat(),
                "strategy": "baseline"}
        stopped = replay(rows, symbol, **args)
        self.assertEqual(stopped["state"], "mark_derived_assumed_cost")
        self.assertEqual(stopped["exit_reason"], "trailing_stop")
        self.assertLess(stopped["modeled_after_assumed_cost_dollars"], 0)
        quiet = [{**r, "payload": {**r["payload"], "snapshot": {"latestQuote":
                 {"bp": 1.12, "ap": 1.20}}}} for r in rows]
        self.assertEqual(replay(quiet, symbol, **args)["exit_reason"], "end_of_day")
        for row in rows[1:]:
            row["payload"]["snapshot"]["latestQuote"]["ap"] = 1.30
            row["payload"]["snapshot"]["latestQuote"]["bp"] = 1.25
        missed = replay(rows, symbol, **args)
        self.assertEqual(missed["state"], "missed_limit")
        self.assertEqual(missed["modeled_after_assumed_cost_dollars"], 0)
        rows.pop(2)
        rows.pop(2)
        rows.pop(2)
        self.assertEqual(replay(rows, symbol, **args)["state"], "unresolved")


if __name__ == "__main__":
    unittest.main()
