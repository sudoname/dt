"""Tests for the statistical validation module. No network; tiny models."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from option_ml_dataset import FEATURE_NAMES, TARGET_NAMES
from option_tournament import run as tournament_run
from option_validation import (TESTED_ARMS, block_bootstrap, calibration,
                               cross_check, daily_net, run, walk_forward)

CALL = "SPY261231C00500000"
PUT = "SPY261231P00500000"

NN_MODEL = {"train_end": "2024-12-31", "mean": [0.0] * 10,
            "scale": [1.0] * 10, "temperature": 1.0,
            "classifier": [{"weights": [[-5.0] + [0.0] * 9,
                                        [0.0] * 10,
                                        [5.0] + [0.0] * 9],
                            "biases": [0.0, 0.0, 0.0]}]}


def _row(day, symbol, value, *, direction="call", x=0.0, dte=1.0, dist=5.0):
    feats = [0.0] * len(FEATURE_NAMES)
    feats[0] = x
    feats[FEATURE_NAMES.index("days_to_expiry")] = dte
    feats[FEATURE_NAMES.index("abs_strike_distance_bps")] = dist
    if value is None:
        targets = {name: None for name in TARGET_NAMES}
        by_friction = {k: None for k in ("1.0", "1.25", "1.5", "2.0")}
        state = "unresolved"
    else:
        targets = {name: None for name in TARGET_NAMES}
        targets["filled"] = 1 if value else 0
        targets["decision_value_usd"] = value
        by_friction = {k: value for k in ("1.0", "1.25", "1.5", "2.0")}
        state = "filled" if value else "missed_fill"
    cohort = ("train" if day <= "2024-12-31" else
              "validation" if day <= "2025-12-31" else "holdout")
    return {"day": day, "symbol": symbol, "cohort": cohort,
            "direction": direction, "spot": 500.0,
            "signal_at": f"{day}T14:50:00Z", "features": feats,
            "state": state, "reason": None, "entry_limit": 2.0,
            "targets": targets,
            "decision_value_usd_by_friction": by_friction}


def _dataset():
    rows = []

    def add(day0, n, unresolved_last=False):
        start = date.fromisoformat(day0)
        for i in range(n):
            day = (start + timedelta(days=i)).isoformat()
            positive = i % 2 == 0
            value = 100.0 if positive else -120.0
            if unresolved_last and i == n - 1:
                value, positive = None, True
            rows.append(_row(day, CALL, value, x=1.0 if positive else -1.0))
            rows.append(_row(day, PUT, -10.0,
                             x=0.5 if positive else -0.5, dist=9.0))
    add("2024-03-01", 40)
    add("2025-03-01", 20)
    add("2026-03-01", 21, unresolved_last=True)
    return rows


class DailyNetTests(unittest.TestCase):
    def test_fills_zero_for_missing_days_and_unresolved(self):
        days = ["2026-01-02", "2026-01-05", "2026-01-06"]
        selected = [_row("2026-01-02", CALL, 100.0),
                    _row("2026-01-02", PUT, -10.0),
                    _row("2026-01-06", CALL, None)]
        self.assertEqual(daily_net(selected, days), [90.0, 0.0, 0.0])


class BootstrapTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(block_bootstrap([], n_boot=50),
                         {"observed_net_usd": 0.0, "n_days": 0,
                          "ci95_usd": [0.0, 0.0], "p_one_sided": 1.0})

    def test_all_zero_is_never_significant(self):
        out = block_bootstrap([0.0] * 20, n_boot=200)
        self.assertEqual(out["p_one_sided"], 1.0)
        self.assertEqual(out["ci95_usd"], [0.0, 0.0])

    def test_all_positive(self):
        out = block_bootstrap([10.0] * 20, n_boot=200)
        self.assertEqual(out["observed_net_usd"], 200.0)
        self.assertEqual(out["ci95_usd"], [200.0, 200.0])
        self.assertEqual(out["p_one_sided"], 0.0)

    def test_alternating_positive_series(self):
        # Every circular 5-block holds >= 2 wins, so each total > 0.
        out = block_bootstrap([100.0, 0.0] * 10, n_boot=200)
        self.assertEqual(out["p_one_sided"], 0.0)
        self.assertGreater(out["ci95_usd"][0], 0.0)

    def test_deterministic(self):
        series = [5.0, -3.0, 2.0, -1.0, 4.0, -2.0, 1.0]
        self.assertEqual(block_bootstrap(series, n_boot=100),
                         block_bootstrap(series, n_boot=100))


class CalibrationTests(unittest.TestCase):
    def test_perfect_probs(self):
        out = calibration([0.0, 1.0, 0.0, 1.0], [0, 1, 0, 1])
        self.assertEqual(out["brier"], 0.0)
        self.assertEqual(out["n"], 4)
        self.assertEqual([b["n"] for b in out["bins"]], [2, 2])
        self.assertEqual(out["bins"][-1]["observed_rate"], 1.0)

    def test_empty(self):
        out = calibration([], [])
        self.assertEqual((out["n"], out["brier"], out["bins"]),
                         (0, None, []))


class CrossCheckTests(unittest.TestCase):
    def test_match_and_mismatch(self):
        selections = {"x": {"holdout": [_row("2026-01-02", CALL, 100.0)]}}
        good = {"arms": {"x": {"cohorts": {"holdout": {"net_usd": 100.0}}}}}
        self.assertEqual(cross_check(selections, good),
                         {"cells_checked": 1, "max_abs_diff_usd": 0.0,
                          "ok": True})
        bad = {"arms": {"x": {"cohorts": {"holdout": {"net_usd": 999.0}}}}}
        with self.assertRaises(ValueError):
            cross_check(selections, bad)


class WalkForwardTests(unittest.TestCase):
    def test_only_folds_with_rows_run(self):
        out = walk_forward(_dataset(), quick=True)
        self.assertEqual([f["fold_start"] for f in out["folds"]],
                         ["2026-01-01"])
        fold = out["folds"][0]
        self.assertEqual(fold["n_fold_refs"], 21)
        self.assertEqual(fold["n_threshold_refs"], 20)
        ridge = fold["arms"]["ridge"]
        self.assertEqual(ridge["net_usd"], 1000.0)
        self.assertEqual(ridge["unresolved_selected"], 1)
        self.assertEqual(out["totals"]["ridge"]["net_usd"], 1000.0)


class RunTests(unittest.TestCase):
    def test_end_to_end_quick(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset = tmp / "ml.jsonl"
            dataset.write_text(
                "".join(json.dumps(r) + "\n" for r in _dataset()),
                encoding="utf-8")
            model = tmp / "nn.json"
            model.write_text(json.dumps(NN_MODEL), encoding="utf-8")
            tournament_path = tmp / "tournament.json"
            tournament_run(dataset, tournament_path, model_path=model,
                           quick=True, log=lambda *a, **k: None)
            out = tmp / "validation.json"
            result = run(dataset, tournament_path, out, model_path=model,
                         n_boot=300, quick=True, log=lambda *a, **k: None)
            text = out.read_text(encoding="utf-8")
        self.assertNotIn("Infinity", text)
        self.assertEqual(json.loads(text)["schema"],
                         "dt-options-validation-v1")
        check = result["tournament_cross_check"]
        self.assertTrue(check["ok"])
        self.assertGreater(check["cells_checked"], 20)
        self.assertEqual(result["holdout_days"], 21)
        boot = result["bootstrap_holdout"]
        self.assertEqual(set(boot), set(TESTED_ARMS))
        ridge = boot["ridge"]
        self.assertEqual(ridge["observed_net_usd"], 1000.0)
        self.assertEqual(ridge["p_bonferroni"], 0.0)
        self.assertTrue(ridge["significant_bonferroni"])
        gate = boot["frozen_nn_gate"]
        self.assertEqual(gate["observed_net_usd"], 1000.0)
        self.assertEqual(gate["unresolved_selected"], 1)
        self.assertIn("ridge", result["verdict"]["significant_arms"])
        self.assertTrue(
            result["verdict"]["any_tested_arm_significant_bonferroni"])
        self.assertEqual(result["calibration_logistic_holdout"]["n"], 20)
        self.assertEqual(len(result["walk_forward"]["folds"]), 1)


if __name__ == "__main__":
    unittest.main()
