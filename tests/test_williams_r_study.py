"""Independent indicator, execution timing, calendar and dollar checks."""
import csv
import hashlib
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from williams_r_study import (
    Day, close_equity, cost_summary, max_drawdown, read_daily, registration, replay,
    sleeve_pnl, summarize_arm, trade_ledger, verdict, williams_r,
)

ROOT = Path(__file__).resolve().parents[1]


def path(*rows):
    return [Day(f"2025-01-{i:02d}", *row) for i, row in enumerate(rows, 1)]


# Day 2 hits -100 in warm-up. Day 3 enters. Day 4 signals again while long.
ENTRY_AND_HOLD = [(100, 110, 90, 100), (100, 110, 90, 90),
                  (95, 100, 89, 89.5), (89, 96, 80, 81)]


class WilliamsRulesTests(unittest.TestCase):
    def test_hand_checked_five_session_indicator(self):
        bars = path((9, 12, 8, 10), (10, 14, 9, 13), (13, 15, 10, 11),
                    (11, 13, 7, 8), (8, 16, 8, 15))
        # Three-session high/low pairs: 15/8, 15/7, 16/7.
        values = williams_r(bars, 3)
        self.assertEqual(values[:2], [None, None])
        for actual, expected in zip(values[2:], [-400/7, -87.5, -100/9]):
            self.assertAlmostEqual(actual, expected, delta=1e-9)
        self.assertAlmostEqual(williams_r(bars, 5)[-1], -100/9, delta=1e-9)

    def test_flat_range_and_first_n_sessions_cannot_signal(self):
        flat = path(*[(100, 100, 100, 100)] * 4)
        self.assertEqual(williams_r(flat, 2), [None] * 4)
        self.assertFalse(any(s.entry_signal for s in replay(flat, 2)))
        sessions = replay(path(*ENTRY_AND_HOLD), 2)
        self.assertEqual(sessions[1].percent_r, -100)
        self.assertFalse(sessions[1].entry_signal)
        self.assertTrue(sessions[2].entry_signal)

    def test_percent_r_exit_and_duplicate_signal_ignored(self):
        sessions = replay(path(*ENTRY_AND_HOLD, (81, 97, 81, 96)), 2)
        self.assertTrue(sessions[3].entry_signal)
        self.assertIsNone(sessions[3].opened)
        self.assertEqual(sessions[3].position_at_close, sessions[2].opened)
        self.assertEqual(sessions[4].exit_reasons, ("percent_r_above_minus_30",))
        self.assertEqual(sessions[4].closed.entry, 89.5)
        self.assertEqual([s.exposed for s in sessions], [False, False, False, True, True])

    def test_previous_high_exit_consumes_simultaneous_entry(self):
        # 97 beats the previous high of 96, but the spike to 300 keeps %R below -90.
        bars = path(*ENTRY_AND_HOLD, (81, 300, 81, 97), (200, 300, 100, 250))
        for next_open in (False, True):
            sessions = replay(bars, 2, next_open=next_open)
            exit_day = sessions[4]
            self.assertTrue(exit_day.entry_signal)
            self.assertEqual(exit_day.exit_reasons, ("close_above_previous_high",))
            self.assertIsNone(exit_day.position_at_close)
            self.assertIsNone(exit_day.pending_next_open)
            self.assertIsNone(sessions[5].opened)
            self.assertEqual(len(trade_ledger(sessions)), 1)

    def test_threshold_equality_is_not_a_trigger(self):
        bars = path((100, 110, 10, 50), (50, 110, 10, 50), (50, 110, 10, 20),
                    (20, 110, 10, 19), (19, 110, 10, 80), (80, 110, 10, 81))
        sessions = replay(bars, 2)
        self.assertFalse(sessions[2].entry_signal)  # Exactly -90.
        self.assertIsNotNone(sessions[3].opened)
        self.assertIsNone(sessions[4].closed)       # Exactly -30.
        self.assertIsNotNone(sessions[5].closed)

    def test_next_open_fill_can_exit_at_that_close(self):
        bars = path(*ENTRY_AND_HOLD[:3], (105, 125, 103, 121))
        sessions = replay(bars, 2, next_open=True)
        self.assertIsNone(sessions[2].position_at_close)
        self.assertEqual(sessions[2].pending_next_open, bars[2].date)
        self.assertEqual(sessions[3].opened.entry, 105)
        self.assertEqual(sessions[3].closed, sessions[3].opened)
        self.assertTrue(sessions[3].exposed)
        self.assertIsNone(sessions[3].overnight_gap_pct)

    def test_appending_future_bars_preserves_signals_orders_and_fills(self):
        bars = path(*ENTRY_AND_HOLD, (81, 300, 81, 97), (97, 100, 80, 80),
                    (79, 84, 60, 61), (55, 120, 53, 118))
        for next_open in (False, True):
            full = replay(bars, 2, next_open=next_open)
            self.assertEqual(len(trade_ledger(full)), 2)
            for n in range(1, len(bars) + 1):
                prefix = replay(bars[:n], 2, next_open=next_open)
                self.assertEqual(prefix, full[:n])
                self.assertEqual(trade_ledger(prefix),
                                 [t for t in trade_ledger(full) if t["date"] <= bars[n-1].date])


class WilliamsAccountingTests(unittest.TestCase):
    def test_dollar_replay_costs_and_buy_hold(self):
        qty = 4999 / 100.05
        net = qty * 110 * 0.9995 - 1 - 5000
        self.assertAlmostEqual(sleeve_pnl(100, 110, 5), net)
        self.assertAlmostEqual(sleeve_pnl(100, 110, 5, sold=False), qty * 110 - 5000)
        self.assertAlmostEqual(sleeve_pnl(100, 110, 0), 500)
        dates = ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"]
        trades = [{"date": d, "pnl": {"5": x}} for d, x in zip(dates, (10, -4))]
        m = cost_summary(dates, trades, 5, [5000, 5010, 5006, 5006, 5006], 100, 110)
        self.assertEqual((m["win_rate_pct"], m["profit_factor"]), (50, 2.5))
        self.assertAlmostEqual(m["buy_hold_return_pct"], net / 50)
        self.assertAlmostEqual(m["mean_net_bps_per_trade"], 6)
        self.assertEqual(m["mean_net_pnl_per_session"], 1.5)
        self.assertEqual(m["worst_trade_usd"], -4)
        self.assertEqual(m["max_close_drawdown_usd"], 4)
        self.assertEqual(m["mean_per_session_95ci"], [-3.0, 7.5])

    def test_cross_boundary_and_unfinished_trade_keep_their_marks(self):
        bars = path(*ENTRY_AND_HOLD, (81, 97, 81, 96))
        groups = {"first": [{"index": 0}, {"index": 3}], "second": [{"index": 4}]}
        arm = summarize_arm(bars, groups, 2, include_trades=True)
        first, second = arm["cohorts"].values()
        self.assertEqual((first["trades"], second["trades"]), (0, 1))
        self.assertIsNotNone(first["position_at_end"])
        self.assertIsNone(second["position_at_end"])
        self.assertEqual(second["sessions_exposed"], 1)
        unrealized = 5000 * (81/89.5 - 1)
        m = first["by_cost_bps_per_side"]["0"]
        self.assertEqual(m["marked_pnl_usd"], round(unrealized, 2))
        self.assertEqual(m["max_close_drawdown_usd"], round(-unrealized, 2))
        self.assertIsNone(m["win_rate_pct"])
        self.assertIsNone(m["profit_factor"])
        self.assertEqual(second["by_cost_bps_per_side"]["0"]["profit_factor"], "infinity")
        prefix = replay(bars[:4], 2)
        self.assertFalse(trade_ledger(prefix))
        self.assertAlmostEqual(max_drawdown(close_equity(prefix, 0)), -unrealized)

    def test_verdict_requires_both_strict_inequalities(self):
        for pf, lower, yes in [(1, 2, False), (2, 0, False), (2, -1, False),
                               (None, 1, False), (1.01, .001, True), ("infinity", 1, True)]:
            m = {"profit_factor": pf, "mean_per_session_95ci": [lower, 3]}
            self.assertEqual(verdict(m), "supported in this window" if yes
                             else "not supported in this window")


class WilliamsInputTests(unittest.TestCase):
    def test_daily_derivation_matches_independent_minute_reads(self):
        csv_path = ROOT / "data/spy_1min.csv"
        bars, excluded = read_daily(csv_path)
        daily = {b.date: b for b in bars}
        self.assertEqual((len(daily), excluded), (498, 6))
        self.assertNotIn("2024-11-29", daily)  # Early close.
        samples = {"20240311": [], "20250103": [], "20260313": []}
        with csv_path.open(newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                if row["idte"] in samples:
                    samples[row["idte"]].append(row)
        for rows in samples.values():
            rows.sort(key=lambda row: row["iminu"])
            self.assertEqual(len(rows), 390)
            first = datetime.strptime(rows[0]["iminu"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            local = first.astimezone(ZoneInfo("America/New_York"))
            self.assertEqual((local.hour, local.minute), (9, 30))
            day = local.date().isoformat()
            self.assertEqual(daily[day], Day(day, float(rows[0]["popn"]),
                                             max(float(r["phgh"]) for r in rows),
                                             min(float(r["plow"]) for r in rows),
                                             float(rows[-1]["pcls"])))

    def test_registered_rule_digest_matches_verbatim_protocol_section(self):
        reg = registration()
        spec = (ROOT / "WILLIAMS_R_SPEC.md").read_text(encoding="utf-8")
        rules = spec[spec.index("## The published rules"):spec.index("## Arms")].strip()
        self.assertEqual(reg["frozen_rules"], rules)
        self.assertEqual(reg["frozen_rules_sha256"], hashlib.sha256(rules.encode()).hexdigest())
