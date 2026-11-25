import json
import math
import unittest
from datetime import datetime, timezone

from gap_study import (_quantiles, attach_gaps, build_report, gap_diagnostics,
                       orb_gap_rule, session_gaps, split_cohorts)
from nn_forecast import FEATURES, NeuralForecast


def bar(o, c):
    return {"o": o, "h": max(o, c), "l": min(o, c), "c": c, "v": 100.0}


def row(day, *, gap=1.0, baseline="call", return_bps=5.0, label=1):
    return {"day": day, "features": [0.0] * 10, "return_bps": return_bps,
            "label": label, "baseline": baseline, "gap_bps": gap}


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
    def test_schema_required_keys_and_no_decisions(self):
        rows = ([row(f"2024-03-{i + 1:02d}") for i in range(30)] +
                [row(f"2025-03-{i + 1:02d}") for i in range(30)] +
                [row(f"2026-03-{i + 1:02d}") for i in range(30)])
        report = build_report(rows, cost_bps=10.0, include_models=False,
                              now=datetime(2026, 11, 25, tzinfo=timezone.utc))
        self.assertEqual(report["schema"], "dt-gap-study-v1")
        for key in ("generated_at_utc", "cohorts", "diagnostics",
                    "orb_gap_filter", "model_variants", "promotion"):
            self.assertIn(key, report)
        self.assertTrue(report["promotion"].startswith("blocked"))
        self.assertEqual(report["model_variants"], {"skipped": "disabled"})
        self.assertNotIn("decisions", json.dumps(report))


class FrozenArmIntegrationTests(unittest.TestCase):
    def test_full_study_on_real_data_leaves_frozen_arm_unchanged(self):
        try:
            import numpy  # noqa: F401
            import sklearn  # noqa: F401
        except ImportError:
            self.skipTest("numpy/scikit-learn unavailable")
        from gap_study import gap_samples
        frozen = NeuralForecast().sha256
        report = build_report(gap_samples("data/spy_1min.csv"), cost_bps=10.0)
        self.assertEqual(report["schema"], "dt-gap-study-v1")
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
