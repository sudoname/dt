"""Frozen rule, causality, attribution, and gate tests for Study 10."""

import json
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import filtered_945_orb as f
import patternexit_945_orb as p


def session(high=101, low=99, op=100):
    return [(op, high, low, op)] * 390


def breakout(bars, offset=20, side=1):
    high, low, op = f.opening_range(bars)
    close = high + 0.1 if side == 1 else low - 0.1
    bars[offset-1] = (op, max(op, close), min(op, close), close)
    bars[offset] = (close, close, close, close)


class FilteredORBTests(unittest.TestCase):
    def test_opening_and_strict_signal_edges(self):
        bars = session()
        bars[14] = (100, 103, 97, 100)
        self.assertEqual(f.opening_range(bars), (103, 97, 100))
        bars[9] = (100, 103, 97, 103)
        bars[19] = (100, 103, 97, 103)
        bars[24] = (100, 103, 97, 97)
        self.assertIsNone(f.signal(bars, f.ARMS[0]))
        breakout(bars, 30, -1)
        breakout(bars, 35, 1)
        self.assertEqual(f.signal(bars, f.ARMS[0]), (30, -1))

    def test_cutoff_inclusive_and_later_signals(self):
        bars = session()
        breakout(bars, 95)
        self.assertIsNone(f.signal(bars, f.ARMS[2]))
        self.assertEqual(f.signal(bars, f.ARMS[0]), (95, 1))
        breakout(bars, 90)
        self.assertEqual(f.signal(bars, f.ARMS[2]), (90, 1))
        bars = session()
        breakout(bars, 385)
        self.assertIsNone(f.signal(bars, f.ARMS[0]))
        breakout(bars, 380)
        self.assertEqual(f.signal(bars, f.ARMS[0]), (380, 1))

    def test_range_width_exact_boundary(self):
        bars = session(high=100.15, low=99.851)
        breakout(bars)
        self.assertFalse(f.width_ok(*f.opening_range(bars)))
        self.assertIsNone(f.signal(bars, f.ARMS[1]))
        bars = session(high=100.15, low=99.85)
        breakout(bars)
        self.assertTrue(f.width_ok(*f.opening_range(bars)))
        self.assertEqual(f.signal(bars, f.ARMS[1]), (20, 1))

    def test_sma_causality_and_warmup(self):
        days = {f"2024-04-{i+1:02d}": session(op=100+i) for i in range(22)}
        smas = f.prior_20d_sma(days)
        self.assertIsNone(smas["2024-04-20"])
        self.assertEqual(smas["2024-04-21"], 109.5)
        self.assertEqual(smas["2024-04-22"], 110.5)
        days["2024-04-21"][-1] = (999, 999, 999, 999)
        days["2024-04-22"][-1] = (999, 999, 999, 999)
        self.assertEqual(f.prior_20d_sma(days)["2024-04-21"], 109.5)
        earlier = {d: v for d, v in days.items() if d <= "2024-04-21"}
        self.assertEqual(f.prior_20d_sma(earlier)["2024-04-21"], 109.5)

    def test_sma_equal_decimal_prices_does_not_create_false_bias(self):
        days = {f"2024-04-{i+1:02d}": session(op=100.1) for i in range(21)}
        self.assertEqual(f.prior_20d_sma(days)["2024-04-21"], 100.1)

    def test_trend_alignment_and_first_qualifying(self):
        bars = session()
        breakout(bars, 20, -1)
        breakout(bars, 25, 1)
        self.assertEqual(f.signal(bars, f.ARMS[3], 99), (25, 1))
        self.assertEqual(f.signal(bars, f.ARMS[3], 101), (20, -1))
        self.assertIsNone(f.signal(bars, f.ARMS[3], 100))
        self.assertIsNone(f.signal(bars, f.ARMS[3], None))
        self.assertEqual(f.signal(bars, f.ARMS[4], 99), (25, 1))

    def test_intraday_causal_and_no_reentry(self):
        bars = session()
        breakout(bars, 20, 1)
        stop = f.opening_range(bars)[1]
        bars[21] = (100, 101, stop, 100)
        t = f.trade(bars, *f.signal(bars, f.ARMS[0]), f.ARMS[0])
        later = bars[:]
        breakout(later, 25, -1)
        later[300] = (80, 110, 70, 80)
        self.assertEqual(f.signal(later, f.ARMS[0]), (20, 1))
        self.assertEqual(f.trade(later, 20, 1, f.ARMS[0]), t)
        # Sufficient prefix through terminal bar gives identical signal and exit.
        self.assertEqual(f.signal(bars[:22], f.ARMS[0]), (20, 1))
        self.assertEqual(f.trade(bars[:22], 20, 1, f.ARMS[0]), t)

    def test_sizing_cap_and_wide_r_flags(self):
        self.assertEqual(f.size(500, 0.1), (20, True, False))
        self.assertEqual(f.size(500, 0.1, cap=False), (500, False, False))
        self.assertEqual(f.size(503, 1), (19, True, False))
        self.assertEqual(f.size(500, 50), (1, False, False))
        self.assertEqual(f.size(500, 51), (1, False, True))
        self.assertEqual(f.size(500, 2.5), (20, False, False))
        self.assertEqual(f.size(10001, 1), (0, True, False))

    def test_invalid_first_gap_no_retry(self):
        bars = session()
        breakout(bars, 20)
        bars[20] = (99, 99, 99, 99)
        breakout(bars, 25)
        books, signals, _ = f.replay({"2024-04-01": bars})
        self.assertEqual(signals[f.BASELINE]["2024-04-01"], (20, 1))
        self.assertNotIn("2024-04-01", books[f.BASELINE])

    def test_long_exit_resolution(self):
        arm = f.ARMS[0]
        for bar, price, outcome in (
            ((102, 108, 101, 108), 108, "target"),
            ((101, 101, 99, 99), 99, "stop"),
            ((102, 108, 99, 100), 99, "stop"),
            ((98, 101, 97, 100), 98, "stop"),
            ((110, 111, 109, 110), 108, "target"),
        ):
            with self.subTest(outcome=outcome, bar=bar):
                bars = session()
                bars[20] = (102, 102, 102, 102)
                bars[21] = bar
                t = f.trade(bars, 20, 1, arm)
                self.assertEqual((t["j"], t["exit"], t["outcome"]), (21, price, outcome))

    def test_short_exit_resolution(self):
        arm = f.ARMS[0]
        for bar, price, outcome in (
            ((98, 99, 92, 92), 92, "target"),
            ((98, 101, 98, 100), 101, "stop"),
            ((98, 101, 92, 100), 101, "stop"),
            ((102, 103, 100, 100), 102, "stop"),
            ((90, 91, 89, 90), 92, "target"),
        ):
            with self.subTest(bar=bar):
                bars = session()
                bars[20] = (98, 98, 98, 98)
                bars[21] = bar
                t = f.trade(bars, 20, -1, arm)
                self.assertEqual((t["j"], t["exit"], t["outcome"]), (21, price, outcome))

    def test_flat_bar_open_only(self):
        bars = session()
        bars[20:] = [(102, 103, 101, 102)]*370
        bars[385] = (104, 120, 80, 90)
        t = f.trade(bars, 20, 1, f.ARMS[0])
        self.assertEqual((t["j"], t["exit"], t["outcome"]), (385, 104, "flat"))

    def test_combined_target_and_exact_share_matched(self):
        bars = session()
        bars[20] = (102, 102, 102, 102)
        bars[25] = (99.1, 99.1, 99.1, 99.1)
        actual = f.trade(bars, 20, 1, f.ARMS[4])
        self.assertEqual(actual["target"], 106.5)
        control = f.trade(bars, 25, 1, f.ARMS[4], share_matched=actual["shares"])
        self.assertNotEqual(f.size(control["entry"], 0.1)[0], actual["shares"])
        self.assertEqual(control["shares"], actual["shares"])
        self.assertAlmostEqual(control["planned"], actual["shares"]*0.1)
        self.assertAlmostEqual(control["pnl"]["5"], control["pnl"]["0"] -
                               control["shares"]*(control["entry"]+control["exit"])*0.0005-2)
        candidates = f.control_candidates(bars, actual)
        self.assertTrue(all(t["shares"] == actual["shares"] for t in candidates))
        self.assertTrue(all(Decimal(str(t["entry"]))*t["shares"] <= 10000 for t in candidates))
        self.assertIsNone(f.trade(bars, 25, 1, f.ARMS[4], share_matched=200))

    def test_uncapped_parity_and_costs(self):
        bars = session()
        breakout(bars)
        a = f.trade(bars, 20, 1, f.ARMS[-1])
        b = p.trade(bars, 20, 1)
        self.assertEqual({k: a[k] for k in b}, b)

    def test_empty_statistics_no_warnings(self):
        a = f.summarize(["2026-03-16"], {}, {})
        self.assertEqual(a["trades"], 0)
        self.assertEqual(a["iid"]["session_usd"], [0, 0])
        self.assertIsNone(a["costs"]["5"]["mean_r"])
        self.assertIsNone(f.summarize([], {}, {})["iid"])

    def test_holdout_gate(self):
        def a(n, net, low):
            return {"trades": n, "costs": {"5": {"net": net}},
                    "iid": {"session_usd": [low, low+1]}}
        low = a(40, 1, 0.1)
        self.assertEqual(f.verdict(a(39, 10, 1), low, low, True)[0], "pending_fresh_holdout")
        self.assertEqual(f.verdict(a(40, 10, 1), low, low, False)[0], "pending_fresh_holdout")
        self.assertEqual(f.verdict(a(40, 10, 0), low, low, True)[0], "not supported")
        self.assertEqual(f.verdict(a(40, 1, 1), low, low, True)[0], "not supported")
        self.assertEqual(f.verdict(a(40, 10, 1), low, a(40, 20, 1), True)[0], "not supported")
        self.assertEqual(f.verdict(a(40, 10, 1), low, low, True)[0], "supported")

    def test_replay_stops_at_40th_fresh_trade(self):
        # Fresh dates are synthetic chronological session labels, not a market calendar.
        days = {}
        for i in range(65):
            d = str(date(2026, 2, 24)+timedelta(days=i))
            # Correct opening range around rising session price and prior SMA.
            bars = session(high=101+i, low=99+i, op=100+i)
            breakout(bars)
            days[d] = bars
        books, _, _ = f.replay(days, fresh_limit=40)
        self.assertEqual(sum(d >= f.FRESH_START for d in books[f.HEADLINE]), 40)

    def test_registry_lock_and_calibration_artifact(self):
        self.assertEqual(len(f.registry_lock()), 64)
        r = json.loads(Path(f.OUTPUT.with_suffix(".json")).read_text())
        self.assertEqual(r["status"], "pending_fresh_holdout")
        self.assertFalse(r["deployment"])
        self.assertTrue(r["study9_uncapped_ledger_reconciled"])
        a = r["cohorts"]["spent_2026"]
        self.assertTrue(a["spent"])
        self.assertEqual(len(a["dates"]), 49)
        self.assertAlmostEqual(a["arms"][f.UNCAPPED]["costs"]["5"]["net"], 5.8320982)
        for d, t in r["ledgers"][f.HEADLINE].items():
            self.assertEqual(r["cohorts"]["calibration_all"]["random"]["matched_shares"][d], t["shares"])
            self.assertLessEqual(t["notional"], 10000)
