import unittest
from datetime import datetime, timedelta

from straddle_replay import ET, comparison, implied_variance, normal_straddle

DAY = "2026-03-10"
SIGNAL = datetime.fromisoformat(DAY + "T09:50:00").replace(tzinfo=ET)
CLOSE = SIGNAL.replace(hour=16, minute=0)
CANDIDATE = f"SPY:{DAY}:orb"
CONTRACTS = [{"symbol": f"SPY260310{s}00100000", "expiration_date": DAY,
              "type": r, "strike_price": 100.0, "multiplier": 100}
             for s, r in (("C", "call"), ("P", "put"))]


def event(kind, payload, when):
    return {"kind": kind, "candidate_id": CANDIDATE, "observed_at": when.isoformat(),
            "payload": {**payload, "signal_at": SIGNAL.isoformat()}}


def plan():
    return event("option_universe", {"straddle_contracts": CONTRACTS, "spot_at_selection": 100,
                                     "option_feed": "indicative"}, SIGNAL)


def pair(when, bid, ask):
    return [event("straddle_quote", {"contract": c, "feed": "indicative", "quality": "fresh",
                 "snapshot": {"latestQuote": {"bp": bid, "ap": ask, "t": when.isoformat()}}}, when)
            for c in CONTRACTS]


def report(rows):
    return comparison(rows, [], "indicative", 0.01, None)


class QuoteReplayTests(unittest.TestCase):
    def test_real_bid_and_ask_close_and_spread(self):
        rows = [plan()] + pair(SIGNAL, 2, 2.1) + pair(CLOSE, 0.7, 1)
        row = report(rows)["captured_sessions"][DAY]
        self.assertEqual(row["quote_net_usd_per_one_straddle"], 200)
        self.assertAlmostEqual(row["observed_spread_cost_bps"], 40)
        self.assertEqual(report(rows)["cohorts"]["holdout"]["paired_sessions"], 0)

    def test_missing_stale_crossed_late_or_mixed_feed_legs_are_unresolved(self):
        for bad in (pair(CLOSE - timedelta(minutes=15), 1, 2), pair(CLOSE, 2, 1),
                    pair(CLOSE, 1, 2)[:1], pair(CLOSE + timedelta(seconds=1), 1, 2)):
            self.assertEqual(report([plan()] + pair(SIGNAL, 2, 3) + bad)["status"], "insufficient data")
        legs = pair(SIGNAL, 1, 2)
        legs[0]["payload"]["feed"] = "opra"
        self.assertEqual(report([plan()] + legs)["captured_sessions"][DAY]["status"], "missing_entry_quotes")

    def test_wrong_or_mismatched_contracts_and_ambiguous_plans(self):
        p = plan()
        p["payload"]["straddle_contracts"] = [CONTRACTS[0], dict(CONTRACTS[1], strike_price=99)]
        self.assertEqual(report([p])["captured_sessions"][DAY]["status"], "no_same_strike_0dte_pair")
        self.assertEqual(report([plan(), plan()])["captured_sessions"][DAY]["status"], "ambiguous_plan")

    def test_model_inverse_and_same_day_pairing(self):
        self.assertAlmostEqual(implied_variance(normal_straddle(35, 3), 3), 35**2)
        self.assertIsNone(implied_variance(1, 3))
        bars = [{"c": 100 if i != 10 else 100.1} for i in range(390)]
        historical = [{"day": DAY, "end": 19, "entry": 100, "bars": bars}]
        r = comparison([plan()] + pair(SIGNAL, 2, 3) + pair(CLOSE, 1, 1.1),
                       historical, "indicative", .01, None)
        self.assertEqual(r["cohorts"]["holdout"]["paired_sessions"], 1)
        self.assertIsNotNone(r["captured_sessions"][DAY]["bid_implied_normal_variance_minus_realized_bps2"])
