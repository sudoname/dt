from datetime import datetime, timedelta, timezone
import unittest

from empirical_costs import empirical_column, historical_rates, stock_observations


class CostTests(unittest.TestCase):
    def test_stock_matching_is_feed_instrument_and_time_specific(self):
        now = datetime(2024, 6, 3, 14, tzinfo=timezone.utc)
        def event(when):
            return {"kind": "spy_quote", "observed_at": when.isoformat(), "payload": {
                "feed": "sip", "quality": "fresh", "quote": {"t": when.isoformat(), "bp": 99, "ap": 101}}}
        fill = {"symbol": "SPY", "side": "buy", "at": now, "price": 101}
        future = event(now + timedelta(seconds=1))
        self.assertFalse(stock_observations([future], [fill], "sip")[1])
        quotes, matched = stock_observations([event(now), event(now), future],
            [fill, dict(fill, symbol="SPY240603C00100000"), dict(fill, at=now+timedelta(minutes=1))], "sip")
        self.assertEqual(2, len(quotes))
        self.assertAlmostEqual(100, matched[0][2])
        self.assertEqual(1, len(matched))
        self.assertFalse(stock_observations([event(now)], [fill], "iex")[1])

    def test_insufficient_and_future_costs_never_fill_historical_gaps(self):
        samples = [(f"2024-03-{d:02}", side, 3) for d in range(1, 6)
                   for side in ("buy", "sell") for _ in range(4)]
        self.assertIsNone(historical_rates(samples, "2024-03-05"))
        self.assertEqual({"buy": 3, "sell": 3}, historical_rates(samples, "2024-03-06"))
        self.assertIsNone(empirical_column([12], 2)["expected_net_total"])
        self.assertEqual(0, empirical_column([0], 1)["expected_net_total"])
