import math
import unittest
from datetime import datetime, timezone

from short_premium_study import (build_report, diagnostics, leg_value,
                                 policy_grid, premium_event, select_policy,
                                 simulate, _stats)


def bar(c, h=None, l=None):
    return {"o": c, "h": c if h is None else h, "l": c if l is None else l,
            "c": c}


def session(terminal_factor, *, wiggle=0.0005, length=100):
    """Up-breakout at 19 with a single pre-break wiggle for nonzero pre-vol."""
    bars = [bar(100.0) for _ in range(19)]
    bars[10] = bar(100.0 * math.exp(wiggle), h=100.0 * math.exp(wiggle))
    bars.append(bar(101.0))
    close = 101.0 * terminal_factor
    for _ in range(20, length):
        bars.append(bar(close))
    return bars


def info(sigma, terminal, day="2024-05-01"):
    return {"day": day, "minutes": 80, "sigma_bps": sigma,
            "terminal_bps": terminal}


class LegValueTests(unittest.TestCase):
    def test_straddle_matches_expected_absolute_value(self):
        sigma = 50.0
        self.assertAlmostEqual(2 * leg_value(sigma, 0.0),
                               sigma * math.sqrt(2 / math.pi), places=9)

    def test_monotone_decreasing_in_strike_and_nonnegative(self):
        values = [leg_value(50.0, k) for k in (0.0, 25.0, 50.0, 100.0)]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertGreater(values[-1], 0.0)

    def test_zero_sigma_is_zero(self):
        self.assertEqual(leg_value(0.0, 25.0), 0.0)


class SimulateTests(unittest.TestCase):
    def test_quiet_close_collects_net_premium(self):
        row = info(50.0, 10.0)
        expected = 2 * (leg_value(50.0, 0.0) - leg_value(50.0, 100.0)) - 10.0
        got = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.0)
        self.assertAlmostEqual(got, expected, places=9)

    def test_loss_capped_at_wing_minus_width(self):
        row = info(50.0, 500.0)
        premium = 2 * (leg_value(50.0, 0.0) - leg_value(50.0, 100.0))
        got = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.0)
        self.assertAlmostEqual(got, premium - 100.0, places=9)

    def test_spread_cost_charged_on_legs_and_buyback(self):
        row = info(50.0, 10.0)
        sold, bought = leg_value(50.0, 0.0), leg_value(50.0, 100.0)
        free = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.0)
        got = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.01)
        self.assertAlmostEqual(free - got,
                               0.01 * (2 * (sold + bought) + 10.0), places=9)

    def test_iv_factor_scales_premium_only(self):
        row = info(50.0, 10.0)
        full = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.0)
        scaled = simulate(row, width_bps=0.0, wing_bps=100.0, spread_pct=0.0,
                          iv_factor=0.8)
        premium = 2 * (leg_value(50.0, 0.0) - leg_value(50.0, 100.0))
        self.assertAlmostEqual(full - scaled, 0.2 * premium, places=9)

    def test_strangle_pays_nothing_inside_width(self):
        row = info(50.0, 20.0)
        premium = 2 * (leg_value(50.0, 25.0) - leg_value(50.0, 75.0))
        got = simulate(row, width_bps=25.0, wing_bps=75.0, spread_pct=0.0)
        self.assertAlmostEqual(got, premium, places=9)


class PremiumEventTests(unittest.TestCase):
    def _event(self, bars):
        return {"day": "2024-05-01", "end": 19, "entry": 101.0, "sign": 1.0,
                "bars": bars}

    def test_sigma_and_terminal_from_bars(self):
        row = premium_event(self._event(session(math.exp(0.002))))
        step = 10000 * 0.0005
        self.assertEqual(row["minutes"], 80)
        self.assertAlmostEqual(row["sigma_bps"],
                               math.sqrt(2 * step * step / 18 * 80), places=6)
        self.assertAlmostEqual(row["terminal_bps"], 20.0, places=6)

    def test_flat_pre_break_is_skipped(self):
        row = premium_event(self._event(session(1.0, wiggle=0.0)))
        self.assertIsNone(row)


class SelectionTests(unittest.TestCase):
    def test_grid_has_six_policies(self):
        grid = policy_grid()
        self.assertEqual(len(grid), 6)
        self.assertEqual(len({p["name"] for p in grid}), 6)

    def test_quiet_market_selects_positive_policy(self):
        quiet = [info(50.0, 5.0) for _ in range(3)]
        cohorts = {"train": quiet, "validation": list(quiet), "holdout": []}
        ranked, chosen = select_policy(cohorts, 0.01)
        self.assertEqual(len(ranked), 6)
        self.assertIsNotNone(chosen)
        self.assertGreater(chosen["scores"]["train"]["mean_bps"], 0)
        self.assertGreater(chosen["scores"]["validation"]["mean_bps"], 0)

    def test_trending_market_selects_nothing(self):
        wild = [info(5.0, 300.0) for _ in range(3)]
        cohorts = {"train": wild, "validation": list(wild), "holdout": []}
        _, chosen = select_policy(cohorts, 0.01)
        self.assertIsNone(chosen)

    def test_stats_values(self):
        out = _stats([10.0, -4.0])
        self.assertEqual(out["trades"], 2)
        self.assertEqual(out["mean_bps"], 3.0)
        self.assertEqual(out["win_rate"], 0.5)
        self.assertIsNone(_stats([])["mean_bps"])


class DiagnosticsTests(unittest.TestCase):
    def test_breach_shares_and_ratio(self):
        rows = [info(50.0, 10.0), info(50.0, 60.0), info(50.0, 120.0)]
        cohorts = {"train": rows, "validation": rows, "holdout": []}
        out = diagnostics(cohorts)
        self.assertEqual(out["train"]["breach_share"]["50"], 2 / 3)
        self.assertEqual(out["train"]["breach_share"]["100"], 1 / 3)
        self.assertAlmostEqual(
            out["train"]["abs_terminal_over_sigma_quartiles"][1], 1.2)
        self.assertAlmostEqual(
            out["train"]["model_expected_ratio_if_vol_continues"],
            math.sqrt(2 / math.pi))


class BuildReportTests(unittest.TestCase):
    @staticmethod
    def _sessions(factory):
        sessions = {}
        for month in ("2024-05", "2025-05", "2026-03"):
            for day in range(1, 32):
                sessions[f"{month}-{day:02d}"] = factory()
        return sessions

    def test_quiet_market_scores_holdout_once(self):
        report = build_report(self._sessions(lambda: session(math.exp(0.0002))),
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc),
                              source_sha256="abc")
        self.assertEqual(report["schema"], "dt-short-premium-study-v1")
        self.assertEqual(report["events"]["skipped_no_pre_vol"], 0)
        chosen = report["chosen_policy"]
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["holdout"]["trades"], 31)
        self.assertEqual(len(chosen["holdout_sensitivity"]), 6)
        self.assertIn("spread0.02_iv0.8", chosen["holdout_sensitivity"])
        self.assertNotIn("decisions", report)
        self.assertIn("blocked", report["promotion"])

    def test_trending_market_leaves_holdout_untouched(self):
        report = build_report(self._sessions(lambda: session(math.exp(0.03))))
        self.assertIsNone(report["chosen_policy"])
        self.assertIn("no short-premium structure", report["conclusion"])


if __name__ == "__main__":
    unittest.main()
