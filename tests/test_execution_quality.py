import unittest
from datetime import datetime, timedelta, timezone

from execution_quality import compare


class ExecutionQualityTests(unittest.TestCase):
    def test_same_order_quote_and_fill_with_feed_and_latency(self):
        base = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
        symbol = "SPY261125C00101000"
        row = lambda component, kind, at, payload, source=None: {
            "component": component, "kind": kind, "observed_at": at.isoformat(),
            "source_at": source.isoformat() if source else None,
            "candidate_id": "SPY:2026-11-23:orb", "payload": payload}
        rows = [row("scanner", "option_quote", base, {"contract": symbol,
                "feed": "indicative", "quote": {"bp": 1.1, "ap": 1.2}}, base),
                row("broker", "order_submitted", base + timedelta(seconds=2),
                    {"order": {"id": "o1", "symbol": symbol, "side": "buy"}}),
                row("broker", "account_activity", base + timedelta(seconds=20),
                    {"activity_type": "FILL", "id": "f1", "order_id": "o1",
                     "symbol": symbol, "side": "buy", "qty": "1", "price": "1.21"},
                    base + timedelta(seconds=12))]
        result = compare(rows)
        self.assertEqual(result["orders"][0]["state"], "paper_fill_quote_comparable")
        self.assertEqual(result["orders"][0]["paper_fill_vs_quote_cost_dollars"], 1.0)
        self.assertEqual(result["orders"][0]["first_fill_latency_seconds"], 10)
        self.assertEqual(result["by_feed"]["indicative"]["comparable_orders"], 1)
        rows[0]["source_at"] = (base - timedelta(minutes=1)).isoformat()
        self.assertEqual(compare(rows)["orders"][0]["state"], "fill_quote_unresolved")


if __name__ == "__main__":
    unittest.main()
