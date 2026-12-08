import json
import math
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from gap_study import (_quantiles, attach_features, attach_gaps,
                       attach_premarket, build_report, gap_diagnostics,
                       orb_gap_rule, premarket_features, read_premarket,
                       session_gaps, sma_features, split_cohorts)
from nn_forecast import FEATURES, NeuralForecast


def bar(o, c):
    return {"o": o, "h": max(o, c), "l": min(o, c), "c": c, "v": 100.0}


def row(day, *, gap=1.0, baseline="call", return_bps=5.0, label=1):
    return {"day": day, "features": [0.0] * 10, "return_bps": return_bps,
            "label": label, "baseline": baseline, "gap_bps": gap}


def pm_bar(minute, *, o=100.0, h=None, l=None, c=100.0, v=100.0):
    return {"minute": minute, "o": o, "h": h if h is not None else max(o, c),
            "l": l if l is not None else min(o, c), "c": c, "v": v}


def pm_row(day, *, trend=1.0, **kwargs):
    merged = row(day, **kwargs)
    merged.update({"pm_gap_bps": 1.0, "pm_trend_bps": trend,
                   "pm_range_bps": 2.0, "pm_minutes": 300})
    return merged


class SessionGapTests(unittest.TestCase):
    def test_first_day_excluded_weekend_bridged_and_exact_log_value(self):
        sessions = {
            "2026-01-02": [bar(100.0, 100.5), bar(100.5, 100.0)],
            "2026-01-05": [bar(102.0, 102.0), bar(102.0, 101.0)],
            "2026-01-06": [bar(101.0, 101.0), bar(101.0, 101.0)],
        }
        gaps = session_gaps(sessions)
        self.assertNotIn("2026-01-02", gaps)
        self.assertAlmostEqual(gaps["2026-01-05"], 10000 * math.log(102.0 / 100.0))
        self.assertAlmostEqual(gaps["2026-01-06"], 0.0)

    def test_attach_gaps_drops_rows_without_a_gap(self):
        rows = [{"day": "2026-01-02", "features": [0.0]},
                {"day": "2026-01-05", "features": [0.0]}]
        merged = attach_gaps(rows, {"2026-01-05": 12.5})
        self.assertEqual([r["day"] for r in merged], ["2026-01-05"])
        self.assertEqual(merged[0]["gap_bps"], 12.5)
        self.assertNotIn("gap_bps", rows[1])


class CohortTests(unittest.TestCase):
    def _rows(self):
        train = [row(f"2024-06-{i + 1:02d}") for i in range(29)] + [row("2024-12-31")]
        validation = ([row("2025-01-01")] +
                      [row(f"2025-06-{i + 1:02d}") for i in range(28)] +
                      [row("2025-12-31")])
        holdout = [row("2026-01-01")] + [row(f"2026-02-{i + 1:02d}")
                                         for i in range(29)]
        return train + validation + holdout

    def test_boundary_dates_land_in_the_documented_cohorts(self):
        cohorts = split_cohorts(self._rows())
        self.assertEqual(cohorts["train"][-1]["day"], "2024-12-31")
        self.assertEqual(cohorts["validation"][0]["day"], "2025-01-01")
        self.assertEqual(cohorts["validation"][-1]["day"], "2025-12-31")
        self.assertEqual(cohorts["holdout"][0]["day"], "2026-01-01")

    def test_too_few_rows_raises(self):
        with self.assertRaises(ValueError):
            split_cohorts(self._rows()[:-1])


class OrbGapRuleTests(unittest.TestCase):
    def test_filters_and_cost_math_by_hand(self):
        rows = [
            row("2026-01-05", gap=5.0, baseline="call", return_bps=30.0),
            row("2026-01-06", gap=-5.0, baseline="call", return_bps=-20.0),
            row("2026-01-07", gap=-5.0, baseline="put", return_bps=-40.0),
            row("2026-01-08", gap=0.0, baseline="call", return_bps=15.0),
        ]
        result = orb_gap_rule(rows, 10.0)
        unfiltered = result["unfiltered"]
        self.assertEqual(unfiltered["trades"], 4)
        self.assertAlmostEqual(unfiltered["net_proxy_total_bps"], 25.0)
        self.assertAlmostEqual(unfiltered["win_rate"], 0.75)
        skip = result["skip_opposing_gap"]
        self.assertEqual(skip["trades"], 3)
        self.assertAlmostEqual(skip["net_proxy_total_bps"], 55.0)
        self.assertAlmostEqual(skip["delta_vs_unfiltered_bps"], 30.0)
        aligned = result["aligned_only"]
        self.assertEqual(aligned["trades"], 2)
        self.assertAlmostEqual(aligned["net_proxy_total_bps"], 50.0)
        self.assertAlmostEqual(aligned["win_rate"], 1.0)
        self.assertAlmostEqual(aligned["delta_vs_unfiltered_bps"], 25.0)

    def test_zero_trade_variant_reports_none_rates_not_crashes(self):
        rows = [row("2026-01-05", gap=-5.0, baseline="call", return_bps=30.0)]
        result = orb_gap_rule(rows, 10.0)
        aligned = result["aligned_only"]
        self.assertEqual(aligned["trades"], 0)
        self.assertIsNone(aligned["win_rate"])
        self.assertIsNone(aligned["net_proxy_mean_per_trade_bps"])
        self.assertEqual(aligned["net_proxy_total_bps"], 0.0)
        self.assertAlmostEqual(aligned["delta_vs_unfiltered_bps"], -20.0)


class ReadPremarketTests(unittest.TestCase):
    def test_et_window_filter_and_sorted_output(self):
        # Winter: ET = UTC-5, so 04:00 ET == 09:00 UTC and 09:29 ET == 14:29 UTC.
        lines = ["iminu,popn,phgh,plow,pcls,pvol",
                 "20260105142900,101,102,100,101.5,10",  # 09:29 ET kept
                 "20260105090000,100,101,99,100.5,20",   # 04:00 ET kept
                 "20260105143000,1,1,1,1,1",             # 09:30 ET dropped
                 "20260105085900,1,1,1,1,1"]             # 03:59 ET dropped
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pm.csv"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            days = read_premarket(path)
        self.assertEqual(list(days), ["2026-01-05"])
        bars = days["2026-01-05"]
        self.assertEqual([b["minute"] for b in bars], [240, 569])
        self.assertEqual(bars[0]["c"], 100.5)
        self.assertEqual(bars[1]["h"], 102.0)


class PremarketFeatureTests(unittest.TestCase):
    def _sessions(self):
        return {"2026-01-02": [bar(100.0, 100.0)],
                "2026-01-05": [bar(101.0, 101.0)]}

    def test_exact_log_values_and_anchor(self):
        premarket = {"2026-01-05": [pm_bar(500, c=100.0, h=100.5, l=99.0),
                                    pm_bar(510, c=100.5),
                                    pm_bar(560, c=101.0, h=101.2)]}
        features = premarket_features(premarket, self._sessions())
        values = features["2026-01-05"]
        self.assertAlmostEqual(values["pm_gap_bps"],
                               10000 * math.log(101.0 / 100.0))
        self.assertAlmostEqual(values["pm_trend_bps"],
                               10000 * math.log(101.0 / 100.5))
        self.assertAlmostEqual(values["pm_range_bps"],
                               10000 * math.log(101.2 / 99.0))
        self.assertEqual(values["pm_minutes"], 3)

    def test_trend_none_when_anchor_missing_or_is_last(self):
        sessions = self._sessions()
        no_anchor = premarket_features(
            {"2026-01-05": [pm_bar(540, c=101.0)]}, sessions)
        self.assertIsNone(no_anchor["2026-01-05"]["pm_trend_bps"])
        anchor_is_last = premarket_features(
            {"2026-01-05": [pm_bar(500, c=100.0), pm_bar(510, c=101.0)]},
            sessions)
        self.assertIsNone(anchor_is_last["2026-01-05"]["pm_trend_bps"])

    def test_first_session_has_no_prior_close(self):
        features = premarket_features(
            {"2026-01-02": [pm_bar(500), pm_bar(560)]}, self._sessions())
        self.assertEqual(features, {})

    def test_attach_premarket_drops_unmatched_and_none_trend(self):
        rows = [row("2026-01-05"), row("2026-01-06"), row("2026-01-07")]
        premarket = {
            "2026-01-05": {"pm_gap_bps": 3.0, "pm_trend_bps": 1.5,
                           "pm_range_bps": 4.0, "pm_minutes": 12},
            "2026-01-06": {"pm_gap_bps": 3.0, "pm_trend_bps": None,
                           "pm_range_bps": 4.0, "pm_minutes": 12},
        }
        merged = attach_premarket(rows, premarket)
        self.assertEqual([r["day"] for r in merged], ["2026-01-05"])
        self.assertEqual(merged[0]["pm_trend_bps"], 1.5)
        self.assertNotIn("pm_gap_bps", rows[0])


class SmaFeatureTests(unittest.TestCase):
    def test_exact_values_use_prior_closes_only(self):
        # Closes 1..4 on consecutive days; windows (1, 2) keep history short.
        sessions = {f"2026-01-0{i}": [bar(float(i), float(i))]
                    for i in range(1, 5)}
        features = sma_features(sessions, windows=(1, 2))
        # Days 1 and 2 lack max(windows)=2 prior sessions.
        self.assertEqual(sorted(features), ["2026-01-03", "2026-01-04"])
        day3 = features["2026-01-03"]
        # prior close 2 vs sma1=2 and sma2=(1+2)/2=1.5; today's close 3 unused.
        self.assertAlmostEqual(day3["dist_sma1_bps"], 0.0)
        self.assertAlmostEqual(day3["dist_sma2_bps"],
                               10000 * math.log(2.0 / 1.5))
        day4 = features["2026-01-04"]
        self.assertAlmostEqual(day4["dist_sma2_bps"],
                               10000 * math.log(3.0 / 2.5))

    def test_default_windows_drop_first_fifty_sessions(self):
        sessions = {f"2026-{m:02d}-{d:02d}": [bar(100.0, 100.0)]
                    for m in range(1, 4) for d in range(1, 21)}
        features = sma_features(sessions)
        self.assertEqual(len(features), len(sessions) - 50)
        first = sorted(features)[0]
        self.assertEqual(sorted(sessions).index(first), 50)
        self.assertEqual(set(features[first]),
                         {"dist_sma20_bps", "dist_sma50_bps"})

    def test_attach_features_merges_and_drops(self):
        rows = [row("2026-01-05"), row("2026-01-06")]
        merged = attach_features(rows, {"2026-01-05": {"dist_sma20_bps": 7.0}})
        self.assertEqual([r["day"] for r in merged], ["2026-01-05"])
        self.assertEqual(merged[0]["dist_sma20_bps"], 7.0)
        self.assertNotIn("dist_sma20_bps", rows[0])


class OrbRuleKeyTests(unittest.TestCase):
    def test_rule_filters_on_the_requested_key(self):
        rows = [pm_row("2026-01-05", trend=5.0, gap=-5.0, baseline="call",
                       return_bps=30.0),
                pm_row("2026-01-06", trend=-5.0, gap=5.0, baseline="call",
                       return_bps=-20.0)]
        result = orb_gap_rule(rows, 10.0, key="pm_trend_bps")
        self.assertEqual(result["signal"], "pm_trend_bps")
        self.assertEqual(result["aligned_only"]["trades"], 1)
        self.assertAlmostEqual(result["aligned_only"]["net_proxy_total_bps"],
                               20.0)
        by_gap = orb_gap_rule(rows, 10.0)
        self.assertEqual(by_gap["aligned_only"]["trades"], 1)
        self.assertAlmostEqual(by_gap["aligned_only"]["net_proxy_total_bps"],
                               -30.0)


class DiagnosticsTests(unittest.TestCase):
    def test_quartile_edges_from_train_and_zero_gaps_excluded_from_agreement(self):
        train = [row(f"2024-01-{i + 1:02d}", gap=float(g), return_bps=float(g))
                 for i, g in enumerate((1, 2, 3, 4, 5))]
        holdout = [
            row("2026-01-05", gap=1.0, baseline="call", label=2),
            row("2026-01-06", gap=-1.0, baseline="call", label=0),
            row("2026-01-07", gap=0.0, baseline="put", label=2),
        ]
        cohorts = {"train": train, "validation": [], "holdout": holdout}
        diagnostics = gap_diagnostics(cohorts)
        self.assertEqual(diagnostics["gap_quartile_edges_bps_train"],
                         [2.0, 3.0, 4.0])
        stats = diagnostics["cohorts"]["holdout"]
        self.assertEqual(stats["sessions"], 3)
        self.assertEqual(stats["nonzero_gap_sessions"], 2)
        self.assertAlmostEqual(stats["gap_sign_agrees_with_breakout"], 0.5)
        self.assertEqual(stats["resolved_nonzero_sessions"], 2)
        self.assertAlmostEqual(stats["gap_sign_agrees_with_outcome"], 1.0)
        train_stats = diagnostics["cohorts"]["train"]
        buckets = train_stats["mean_return_bps_by_train_gap_quartile"]
        self.assertEqual(buckets["q1"]["sessions"], 2)  # gaps 1 and 2
        self.assertAlmostEqual(buckets["q1"]["mean_return_bps"], 1.5)
        self.assertEqual(buckets["q4"]["sessions"], 1)  # gap 5

    def test_quantiles_interpolate(self):
        self.assertEqual(_quantiles([1.0, 2.0, 3.0, 4.0]), [1.75, 2.5, 3.25])


class BuildReportTests(unittest.TestCase):
    def _rows(self, factory):
        return ([factory(f"2024-03-{i + 1:02d}") for i in range(30)] +
                [factory(f"2025-03-{i + 1:02d}") for i in range(30)] +
                [factory(f"2026-03-{i + 1:02d}") for i in range(30)])

    def test_schema_required_keys_and_no_decisions(self):
        report = build_report(self._rows(row), cost_bps=10.0,
                              include_models=False,
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc))
        self.assertEqual(report["schema"], "dt-gap-study-v3")
        for key in ("generated_at_utc", "cohorts", "diagnostics",
                    "orb_gap_filter", "model_variants", "promotion"):
            self.assertIn(key, report)
        self.assertTrue(report["promotion"].startswith("blocked"))
        self.assertEqual(report["model_variants"], {"skipped": "disabled"})
        self.assertNotIn("premarket", report)
        self.assertNotIn("decisions", json.dumps(report))

    def test_premarket_section_present_when_rows_supplied(self):
        rows = self._rows(row) + [row("2026-04-01")]
        premarket_rows = self._rows(pm_row)
        report = build_report(rows, cost_bps=10.0, include_models=False,
                              premarket_rows=premarket_rows,
                              premarket_sha256="abc",
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc))
        section = report["premarket"]
        self.assertEqual(section["source_sha256"], "abc")
        self.assertEqual(section["rows"], 90)
        self.assertEqual(section["rows_dropped_without_premarket"], 1)
        self.assertEqual(section["pm_minutes_mean"], 300.0)
        self.assertEqual(set(section["diagnostics"]),
                         {"pm_gap_bps", "pm_trend_bps"})
        self.assertEqual(section["diagnostics"]["pm_trend_bps"]["signal"],
                         "pm_trend_bps")
        self.assertEqual(set(section["orb_filters"]),
                         {"pm_gap_bps", "pm_trend_bps"})
        self.assertIn("holdout", section["orb_filters"]["pm_gap_bps"])
        self.assertEqual(section["model_variants"], {"skipped": "disabled"})
        self.assertNotIn("decisions", json.dumps(report))

    def test_sma_section_present_when_rows_supplied(self):
        def sma_row(day):
            merged = row(day)
            merged.update({"dist_sma20_bps": 4.0, "dist_sma50_bps": -2.0})
            return merged

        rows = self._rows(row) + [row("2026-04-01")]
        report = build_report(rows, cost_bps=10.0, include_models=False,
                              sma_rows=self._rows(sma_row),
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc))
        section = report["sma_regime"]
        self.assertEqual(section["rows"], 90)
        self.assertEqual(section["rows_dropped_without_history"], 1)
        self.assertEqual(set(section["diagnostics"]),
                         {"dist_sma20_bps", "dist_sma50_bps"})
        self.assertEqual(section["diagnostics"]["dist_sma50_bps"]["signal"],
                         "dist_sma50_bps")
        self.assertIn("holdout", section["orb_filters"]["dist_sma20_bps"])
        self.assertEqual(section["model_variants"], {"skipped": "disabled"})
        self.assertNotIn("decisions", json.dumps(report))


class FrozenArmIntegrationTests(unittest.TestCase):
    def test_full_study_on_real_data_leaves_frozen_arm_unchanged(self):
        try:
            import numpy  # noqa: F401
            # lightgbm (when present) must load before sklearn: on Windows,
            # letting sklearn/scipy load their OpenMP runtime first makes
            # later lib_lightgbm calls die with an access violation.
            try:
                import lightgbm  # noqa: F401
            except ImportError:
                pass
            import sklearn  # noqa: F401
        except ImportError:
            self.skipTest("numpy/scikit-learn unavailable")
        from gap_study import gap_samples
        frozen = NeuralForecast().sha256
        report = build_report(gap_samples("data/spy_1min.csv"), cost_bps=10.0)
        self.assertEqual(report["schema"], "dt-gap-study-v3")
        self.assertTrue(report["promotion"].startswith("blocked"))
        scored = 0
        for family, values in report["model_variants"].items():
            if "skipped" in values:
                continue
            scored += 1
            self.assertEqual(values["base"]["feature_names"], list(FEATURES))
            self.assertEqual(values["with_gap"]["feature_names"],
                             list(FEATURES) + ["gap_bps"])
            self.assertIn("net_proxy_total_bps", values["holdout_delta"])
        self.assertGreaterEqual(scored, 2)
        self.assertEqual(NeuralForecast().sha256, frozen)
        self.assertNotIn("decisions", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
