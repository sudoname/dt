"""Tests for the offline profitability dataset builder.

Synthetic capture events only; nothing here touches a broker or network.
These tests pin the behaviors that corrupted the first real-data run:
abstain outcomes must stay distinct from capture-gap unresolved rows, and
the premium cap must be the live service's cap, not the replay default.
"""
import unittest

from option_profitability_dataset import build


def _quote_event(cid, at, symbol, bid, ask, delta=0.5, quality="fresh"):
    return {
        "kind": "option_chain_quote",
        "candidate_id": cid,
        "observed_at": at,
        "payload": {
            "contract": {"symbol": symbol},
            "quality": quality,
            "snapshot": {
                "latestQuote": {"bp": bid, "ap": ask},
                "greeks": {"delta": delta, "gamma": 0.01, "theta": -0.05},
                "impliedVolatility": 0.25,
            },
        },
    }


def _plan(contracts, created="2026-11-23T15:25:00+00:00",
          deadline="2026-11-23T16:25:00+00:00",
          exit_until="2026-11-23T15:30:00+00:00"):
    return ("cid-1",
            {"deadline": deadline, "exit_capture_until": exit_until,
             "contracts": [{"symbol": s} for s in contracts]},
            created, "finished")


def _ts(seconds):
    minute, sec = divmod(seconds, 60)
    return f"2026-11-23T15:{25 + minute:02d}:{sec:02d}+00:00"


def _path(cid, symbol, bids, ask, delta=0.5):
    """Fresh quote every 15s; bid follows bids, ask constant."""
    return [_quote_event(cid, _ts(15 * i), symbol, b, ask, delta)
            for i, b in enumerate(bids)]


class BuildTests(unittest.TestCase):
    def test_take_profit_path_yields_filled_row_with_net(self):
        # ask 1.00 -> limit 1.02; bid reaching 1.60 >= 1.5*limit takes profit.
        # Seven 15s ticks cover the whole 90s entry window (no entry_path_gap).
        events = _path("cid-1", "SPY261124C00726000",
                       [0.95, 0.95, 1.00, 1.60, 1.60, 1.60, 1.60], ask=1.00)
        rows = build([_plan(["SPY261124C00726000"])], events)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["state"], "filled")
        self.assertEqual(row["reason"], "take_profit")
        self.assertTrue(row["baseline"])
        # exit proxy 1.58, entry 1.02 -> 100*0.56 - 1.00 fee = 55.00
        self.assertAlmostEqual(row["net_usd"], 55.0, places=2)

    def test_premium_cap_matches_live_service_not_replay_default(self):
        # $3.20 ask = $320 premium: tradable under the live $2000 cap,
        # blocked under the old replay default of $200.
        events = _path("cid-1", "SPY261124C00726000",
                       [3.10, 3.10, 3.20, 5.00, 5.00, 5.00, 5.00], ask=3.20)
        plan = _plan(["SPY261124C00726000"])
        default_rows = build([plan], events)
        self.assertEqual(default_rows[0]["state"], "filled")
        capped_rows = build([plan], events, max_premium=200.0)
        self.assertEqual(capped_rows[0]["state"], "abstain")
        self.assertEqual(capped_rows[0]["reason"], "entry_premium_blocked")

    def test_live_sixty_second_cadence_resolves_under_default_poll(self):
        # The live capture service is cron-driven once a minute. Under the
        # old replay default of 15s polls (35s gap tolerance) every real 60s
        # inter-tick gap became an entry_path_gap and zeroed out the whole
        # dataset; the builder default must accept the real cadence while an
        # explicit poll_seconds=15 still reproduces the old failure.
        sym = "SPY261124C00726000"
        events = [_quote_event("cid-1", _ts(60 * i), sym, b, 1.00)
                  for i, b in enumerate([0.95, 0.95, 1.60, 1.60, 1.60])]
        rows = build([_plan([sym])], events)
        self.assertEqual(rows[0]["state"], "filled")
        self.assertEqual(rows[0]["reason"], "take_profit")
        tight = build([_plan([sym])], events, poll_seconds=15.0)
        self.assertEqual(tight[0]["state"], "unresolved")
        self.assertEqual(tight[0]["reason"], "entry_path_gap")

    def test_abstain_is_not_reported_as_unresolved(self):
        # Wide spread blocks entry on fully observed quotes.
        events = _path("cid-1", "SPY261124C00726000",
                       [0.50, 0.50, 0.50, 0.50], ask=1.00)
        rows = build([_plan(["SPY261124C00726000"])], events)
        self.assertEqual(rows[0]["state"], "abstain")
        self.assertEqual(rows[0]["reason"], "entry_spread_blocked")

    def test_capture_gap_is_unresolved_with_reason(self):
        # Only one quote: the entry window has no follow-up ticks.
        events = [_quote_event("cid-1", _ts(0), "SPY261124C00726000", 0.95, 1.00)]
        rows = build([_plan(["SPY261124C00726000"])], events)
        self.assertEqual(rows[0]["state"], "unresolved")
        self.assertEqual(rows[0]["reason"], "entry_path_gap")

    def test_missed_limit_maps_to_missed_fill_worth_zero(self):
        # Ask gaps up right after the decision quote and never crosses limit;
        # keep bid/ask sane and the path covered through the entry window.
        sym = "SPY261124C00726000"
        events = [_quote_event("cid-1", _ts(0), sym, 0.95, 1.00)]
        events += [_quote_event("cid-1", _ts(15 * i), sym, 1.90, 2.00)
                   for i in range(1, 22)]
        rows = build([_plan([sym], exit_until=_ts(315))], events)
        self.assertEqual(rows[0]["state"], "missed_fill")
        self.assertEqual(rows[0]["net_usd"], 0.0)

    def test_common_decision_clock_drops_late_first_quotes(self):
        sym_a, sym_b = "SPY261124C00726000", "SPY261124P00726000"
        events = _path("cid-1", sym_a, [0.95, 0.95, 1.60], ask=1.00)
        # sym_b's first fresh quote arrives one poll later than sym_a's.
        events += [_quote_event("cid-1", _ts(15 * i), sym_b, 0.95, 1.00)
                   for i in range(1, 4)]
        rows = build([_plan([sym_a, sym_b])], events)
        self.assertEqual([r["contract"] for r in rows], [sym_a])

    def test_baseline_is_delta_nearest_half(self):
        sym_a, sym_b = "SPY261124C00726000", "SPY261124C00727000"
        events = _path("cid-1", sym_a, [0.95, 0.95, 1.60], ask=1.00, delta=0.80)
        events += _path("cid-1", sym_b, [0.95, 0.95, 1.60], ask=1.00, delta=0.48)
        rows = build([_plan([sym_a, sym_b])], events)
        marks = {r["contract"]: r["baseline"] for r in rows}
        self.assertFalse(marks[sym_a])
        self.assertTrue(marks[sym_b])

    def test_stale_and_malformed_quotes_are_excluded(self):
        sym = "SPY261124C00726000"
        events = [_quote_event("cid-1", _ts(0), sym, 0.95, 1.00, quality="stale")]
        bad = _quote_event("cid-1", _ts(15), sym, 0.95, 1.00)
        del bad["payload"]["snapshot"]["greeks"]["delta"]
        events.append(bad)
        self.assertEqual(build([_plan([sym])], events), [])

    def test_unfinished_plans_are_skipped(self):
        sym = "SPY261124C00726000"
        events = _path("cid-1", sym, [0.95, 0.95, 1.60], ask=1.00)
        plan = ("cid-1", {"deadline": _ts(3600), "contracts": [{"symbol": sym}]},
                _ts(0), None)
        self.assertEqual(build([plan], events), [])


if __name__ == "__main__":
    unittest.main()
