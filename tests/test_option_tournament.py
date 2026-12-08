"""Tests for the profitability tournament. No network; tiny models."""
import json
import math
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from option_ml_dataset import FEATURE_NAMES, TARGET_NAMES
from option_tournament import (day_picks, ensemble_scores, evaluate,
                               nn_direction, pick_threshold, reference_rows,
                               run)

CALL = "SPY261231C00500000"
PUT = "SPY261231P00500000"

# Single-layer classifier: logits = (-5*x0, 0, 5*x0); x0=+1 -> call,
# x0=-1 -> put, x0=0 -> abstain.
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


class ReferenceRowTests(unittest.TestCase):
    def test_direction_matched_nearest_contract(self):
        rows = [_row("2026-01-05", "SPY260106C00500000", 1.0, dte=2, dist=5),
                _row("2026-01-05", "SPY260107C00500000", 2.0, dte=1, dist=9),
                _row("2026-01-05", "SPY260107P00500000", 3.0, dte=1, dist=1),
                _row("2026-01-02", CALL, 4.0)]
        refs = reference_rows(rows)
        self.assertEqual([(r["day"], r["symbol"]) for r in refs],
                         [("2026-01-02", CALL),
                          ("2026-01-05", "SPY260107C00500000")])

    def test_put_direction_picks_puts(self):
        rows = [_row("2026-01-05", CALL, 1.0, direction="put"),
                _row("2026-01-05", PUT, 2.0, direction="put")]
        self.assertEqual([r["symbol"] for r in reference_rows(rows)], [PUT])


class EvaluateTests(unittest.TestCase):
    def test_complete_accounting(self):
        rows = [_row("2026-01-02", CALL, 100.0),
                _row("2026-01-05", CALL, 0.0),
                _row("2026-01-06", CALL, None)]
        out = evaluate(rows)
        self.assertEqual(out["n_selected"], 3)
        self.assertEqual(out["n_resolved"], 2)
        self.assertEqual(out["unresolved_selected"], 1)
        self.assertEqual(out["n_filled"], 1)
        self.assertEqual(out["net_usd"], 100.0)
        self.assertEqual(out["mean_usd"], 50.0)
        self.assertEqual(out["win_rate"], 0.5)
        self.assertEqual(out["net_usd_by_friction"]["2.0"],
                         {"n": 2, "net_usd": 100.0})

    def test_empty_selection(self):
        out = evaluate([])
        self.assertEqual((out["n_selected"], out["net_usd"],
                          out["win_rate"]), (0, 0.0, 0.0))


class ThresholdTests(unittest.TestCase):
    def test_maximizes_net(self):
        rows = [_row("2026-01-02", CALL, -50.0),
                _row("2026-01-05", CALL, 10.0),
                _row("2026-01-06", CALL, 20.0)]
        self.assertEqual(pick_threshold([1.0, 2.0, 3.0], rows), (2.0, 30.0))

    def test_all_losers_abstains(self):
        rows = [_row("2026-01-02", CALL, -50.0)]
        self.assertEqual(pick_threshold([1.0], rows), (math.inf, 0.0))

    def test_empty_abstains(self):
        self.assertEqual(pick_threshold([], []), (math.inf, 0.0))


class NnDirectionTests(unittest.TestCase):
    def test_margin_gate(self):
        up = [1.0] + [0.0] * 9
        down = [-1.0] + [0.0] * 9
        flat = [0.0] * 10
        self.assertEqual(nn_direction(NN_MODEL, up), "call")
        self.assertEqual(nn_direction(NN_MODEL, down), "put")
        self.assertEqual(nn_direction(NN_MODEL, flat), "abstain")


class DayPickTests(unittest.TestCase):
    def test_argmax_per_day_sorted(self):
        rows = [_row("2026-01-05", CALL, 1.0), _row("2026-01-05", PUT, 2.0),
                _row("2026-01-02", CALL, 3.0)]
        picks = day_picks([5.0, 7.0, 1.0], rows)
        self.assertEqual([(s, r["symbol"]) for s, r in picks],
                         [(1.0, CALL), (7.0, PUT)])


class EnsembleTests(unittest.TestCase):
    def test_zscore_mean(self):
        scores = {"a": [0.0, 2.0], "b": [10.0, 30.0]}
        stats = {"a": (1.0, 1.0), "b": (20.0, 10.0)}
        self.assertEqual(ensemble_scores(scores, stats), [-1.0, 1.0])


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
            out = tmp / "tournament.json"
            result = run(dataset, out, model_path=model, quick=True,
                         log=lambda *a, **k: None)
            text = out.read_text(encoding="utf-8")
        self.assertNotIn("Infinity", text)
        self.assertEqual(json.loads(text)["schema"],
                         "dt-options-tournament-v1")
        arms = result["arms"]
        self.assertEqual(set(arms), {
            "no_trade", "trade_all_contracts", "trade_all_reference",
            "frozen_nn_gate", "logistic", "ridge", "lightgbm", "mlp", "rf",
            "ensemble", "cost_adjusted_selection"})
        self.assertEqual(arms["no_trade"]["cohorts"]["holdout"]["net_usd"],
                         0.0)
        # 10 winners (+100), 10 losers (-120), 21 puts (-10), 1 unresolved.
        all_hold = arms["trade_all_contracts"]["cohorts"]["holdout"]
        self.assertEqual(all_hold["n_selected"], 42)
        self.assertEqual(all_hold["unresolved_selected"], 1)
        self.assertEqual(all_hold["net_usd"], 1000.0 - 1200.0 - 210.0)
        # The frozen gate keeps exactly the x=+1 call days (incl. the
        # unresolved one, which is reported, never dropped).
        gate_hold = arms["frozen_nn_gate"]["cohorts"]["holdout"]
        self.assertEqual(gate_hold["n_selected"], 11)
        self.assertEqual(gate_hold["unresolved_selected"], 1)
        self.assertEqual(gate_hold["net_usd"], 1000.0)
        # A linear model separates the signal and abstains from losers.
        ridge_hold = arms["ridge"]["cohorts"]["holdout"]
        self.assertEqual(ridge_hold["net_usd"], 1000.0)
        self.assertIsNotNone(arms["ridge"]["threshold"])
        self.assertEqual(arms["ridge"]["threshold_frozen_on"], "validation")
        board = result["leaderboard_holdout"]
        nets = [e["holdout_net_usd"] for e in board]
        self.assertEqual(nets, sorted(nets, reverse=True))
        self.assertEqual(result["dataset"]["rows"], 162)
        self.assertEqual(result["dataset"]["reference_days"], 81)


if __name__ == "__main__":
    unittest.main()
