import math
import unittest
from datetime import datetime, timezone

from exit_vol_study import (breakout_events, build_report, excursions,
                            policy_grid, realized_vol, select_policy,
                            simulate_exit, _stats)


def bar(c, h=None, l=None):
    return {"o": c, "h": c if h is None else h, "l": c if l is None else l,
            "c": c}


def flat(count=19, price=100.0):
    return [bar(price) for _ in range(count)]


def event(bars, end=19, sign=1.0):
    return {"day": "2024-05-01", "end": end, "entry": float(bars[end]["c"]),
            "sign": sign, "bars": bars}


def winning_bars(length=100):
    """Up-breakout at 19 then +1 bp per minute with no adverse excursion."""
    bars = flat()
    bars.append(bar(101.0, h=101.0, l=100.0))
    prev = 101.0
    for i in range(20, length):
        c = 101.0 * math.exp(0.0001 * (i - 19))
        bars.append(bar(c, h=c, l=prev))
        prev = c
    return bars


def losing_bars(length=100):
    """Up-breakout at 19 then -5 bps per minute with no favorable excursion."""
    bars = flat()
    bars.append(bar(101.0, h=101.0, l=100.0))
    prev = 101.0
    for i in range(20, length):
        c = 101.0 * math.exp(-0.0005 * (i - 19))
        bars.append(bar(c, h=prev, l=c))
        prev = c
    return bars


class BreakoutEventTests(unittest.TestCase):
    def test_up_break_at_first_probe(self):
        events = breakout_events({"2024-05-01": winning_bars()})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["end"], 19)
        self.assertEqual(events[0]["sign"], 1.0)
        self.assertEqual(events[0]["entry"], 101.0)

    def test_down_break_at_later_probe(self):
        bars = flat(24) + [bar(99.0)] + flat(75)
        events = breakout_events({"2024-05-01": bars})
        self.assertEqual(events[0]["end"], 24)
        self.assertEqual(events[0]["sign"], -1.0)
        self.assertEqual(events[0]["entry"], 99.0)

    def test_no_breakout_session_skipped(self):
        self.assertEqual(breakout_events({"2024-05-01": flat(100)}), [])

    def test_sessions_sorted_by_day(self):
        sessions = {"2024-05-02": winning_bars(), "2024-05-01": winning_bars()}
        days = [e["day"] for e in breakout_events(sessions)]
        self.assertEqual(days, ["2024-05-01", "2024-05-02"])


class SimulateExitTests(unittest.TestCase):
    def test_stop_fills_first_when_bar_touches_both(self):
        bars = flat(20)
        bars[19] = bar(101.0)
        bars.append(bar(101.0, h=101.0 * math.exp(0.0030),
                        l=101.0 * math.exp(-0.0015)))
        gross = simulate_exit(event(bars), target_bps=20.0, stop_bps=10.0)
        self.assertEqual(gross, -10.0)

    def test_target_touch_without_stop(self):
        bars = flat(20)
        bars[19] = bar(101.0)
        bars.append(bar(101.0, h=101.0 * math.exp(0.0030),
                        l=101.0 * math.exp(-0.0005)))
        gross = simulate_exit(event(bars), target_bps=20.0, stop_bps=10.0)
        self.assertEqual(gross, 20.0)

    def test_horizon_exit_at_bar_close(self):
        bars = flat(20)
        bars[19] = bar(101.0)
        bars.append(bar(101.0 * math.exp(0.0003)))
        bars.append(bar(101.0 * math.exp(0.0007)))
        bars.append(bar(101.0 * math.exp(0.0050)))
        gross = simulate_exit(event(bars), horizon=2)
        self.assertAlmostEqual(gross, 7.0, places=9)

    def test_session_close_when_horizon_none(self):
        bars = flat(20)
        bars[19] = bar(101.0)
        bars.append(bar(101.0 * math.exp(-0.0012)))
        gross = simulate_exit(event(bars))
        self.assertAlmostEqual(gross, -12.0, places=9)

    def test_short_side_uses_low_for_favorable(self):
        bars = flat(20)
        bars[19] = bar(99.0)
        bars.append(bar(99.0, h=99.0 * math.exp(0.0005),
                        l=99.0 * math.exp(-0.0025)))
        gross = simulate_exit(event(bars, sign=-1.0), target_bps=20.0,
                              stop_bps=10.0)
        self.assertEqual(gross, 20.0)


class ExcursionTests(unittest.TestCase):
    def test_mfe_mae_from_intrabar_extremes(self):
        bars = flat(20)
        bars[19] = bar(101.0)
        bars.append(bar(101.0, h=101.0 * math.exp(0.0010),
                        l=101.0 * math.exp(-0.0020)))
        bars.append(bar(101.0, h=101.0 * math.exp(0.0030),
                        l=101.0 * math.exp(-0.0005)))
        mfe, mae = excursions(event(bars), horizon=2)
        self.assertAlmostEqual(mfe, 30.0, places=9)
        self.assertAlmostEqual(mae, -20.0, places=9)


class RealizedVolTests(unittest.TestCase):
    def test_pre_post_rv_and_drift_share(self):
        bars = flat(19)
        bars.append(bar(101.0))
        for i in range(20, 26):
            bars.append(bar(101.0 * math.exp(0.0001 * (i - 19))))
        out = realized_vol(event(bars))
        step = 10000 * math.log(1.01)
        self.assertAlmostEqual(out["pre_rv_per_min"], step * step / 19,
                               places=9)
        self.assertAlmostEqual(out["post30_rv_per_min"], 1.0, places=9)
        self.assertAlmostEqual(out["post60_rv_per_min"], 1.0, places=9)
        self.assertAlmostEqual(out["drift_share_60"], 1.0, places=9)


class StatsTests(unittest.TestCase):
    def test_stats_values(self):
        out = _stats([20.0, -10.0], 10.0)
        self.assertEqual(out["trades"], 2)
        self.assertEqual(out["gross_mean_bps"], 5.0)
        self.assertEqual(out["net_mean_bps"], -5.0)
        self.assertEqual(out["net_total_bps"], -10.0)
        self.assertEqual(out["win_rate"], 0.5)

    def test_empty_is_none_safe(self):
        out = _stats([], 10.0)
        self.assertEqual(out["trades"], 0)
        self.assertIsNone(out["net_mean_bps"])


class SelectPolicyTests(unittest.TestCase):
    def test_grid_has_150_unique_policies(self):
        grid = policy_grid()
        self.assertEqual(len(grid), 150)
        self.assertEqual(len({p["name"] for p in grid}), 150)

    def test_winner_positive_on_both_insample_cohorts(self):
        cohorts = {"train": [event(winning_bars()) for _ in range(3)],
                   "validation": [event(winning_bars()) for _ in range(3)],
                   "holdout": []}
        ranked, chosen = select_policy(cohorts, cost_bps=10.0)
        self.assertEqual(len(ranked), 150)
        self.assertGreaterEqual(ranked[0]["maximin_net_mean_bps"],
                                ranked[-1]["maximin_net_mean_bps"])
        self.assertIsNotNone(chosen)
        self.assertGreater(chosen["scores"]["train"]["net_mean_bps"], 0)
        self.assertGreater(chosen["scores"]["validation"]["net_mean_bps"], 0)

    def test_no_winner_when_everything_loses(self):
        cohorts = {"train": [event(losing_bars()) for _ in range(3)],
                   "validation": [event(losing_bars()) for _ in range(3)],
                   "holdout": []}
        _, chosen = select_policy(cohorts, cost_bps=10.0)
        self.assertIsNone(chosen)


class BuildReportTests(unittest.TestCase):
    @staticmethod
    def _sessions(factory):
        sessions = {}
        for month, year in (("2024-05", "train"), ("2025-05", "validation"),
                            ("2026-03", "holdout")):
            for day in range(1, 32):
                sessions[f"{month}-{day:02d}"] = factory()
        return sessions

    def test_losing_market_leaves_holdout_untouched(self):
        report = build_report(self._sessions(losing_bars),
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc),
                              source_sha256="abc")
        self.assertEqual(report["schema"], "dt-exit-vol-study-v1")
        self.assertEqual(report["source_sha256"], "abc")
        self.assertIsNone(report["chosen_policy"])
        self.assertIn("no stop/target/horizon policy", report["conclusion"])
        self.assertNotIn("decisions", report)
        self.assertEqual(report["promotion"],
                         "blocked; research study only, frozen forward protocol unchanged")

    def test_winning_market_scores_holdout_once_with_sensitivity(self):
        report = build_report(self._sessions(winning_bars))
        chosen = report["chosen_policy"]
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["holdout"]["trades"], 31)
        self.assertEqual(set(chosen["holdout_cost_sensitivity"]),
                         {"10_bps", "20_bps", "50_bps"})
        self.assertEqual(report["grid"]["policies"], 150)
        self.assertEqual(len(report["grid"]["top_candidates"]), 5)
        self.assertEqual(report["cohorts"]["holdout"]["sessions"], 31)
        self.assertEqual(report["baseline_policy"]["policy"]["name"],
                         "tnone_snone_h60")


if __name__ == "__main__":
    unittest.main()
