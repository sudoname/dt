"""Tests for the offline profitability research harness.

Synthetic rows only; nothing here touches a broker, network, or the frozen
forward protocol. These pin the fail-closed validation behaviors: temporal
leakage must raise, capture-gap unresolved rows must block completeness,
and entry-screen abstentions must count as $0 decisions without blocking.
"""
import unittest
import warnings

from option_profitability_research import evaluate, prepare, run, stamp, value

TRAIN_END = "2026-02-01T00:00:00+00:00"
VALIDATION_END = "2026-03-01T00:00:00+00:00"


def _row(opp, day, features, net=None, state="filled", baseline=False,
         decision="15:30:00", feature="15:30:00", outcome="16:30:00"):
    return {"opportunity_id": opp, "decision_at": f"{day}T{decision}+00:00",
            "feature_at": f"{day}T{feature}+00:00",
            "outcome_at": f"{day}T{outcome}+00:00",
            "features": features, "net_usd": net,
            "state": state, "baseline": baseline}


def _group(opp, day, second_state="filled", second_net=-40.0):
    return [_row(opp, day, [1.0, 0.0], 60.0, baseline=True),
            _row(opp, day, [-1.0, 1.0], second_net, state=second_state)]


def _dataset():
    rows = []
    for i in range(70):  # January: train
        state = "filled" if i % 2 == 0 else "missed_fill"
        net = -40.0 if state == "filled" else None
        rows += _group(f"t{i}", f"2026-01-{(i % 28) + 1:02d}", state, net)
    for i in range(5):   # February: validation
        rows += _group(f"v{i}", f"2026-02-{i + 2:02d}")
    for i in range(5):   # March: holdout
        rows += _group(f"h{i}", f"2026-03-{i + 2:02d}")
    return rows


class StampTests(unittest.TestCase):
    def test_rejects_naive_timestamp(self):
        with self.assertRaises(ValueError):
            stamp("2026-01-01T00:00:00")

    def test_accepts_zulu_suffix(self):
        self.assertEqual(stamp("2026-01-01T00:00:00Z").utcoffset().total_seconds(), 0)


class PrepareTests(unittest.TestCase):
    def test_rejects_feature_after_decision(self):
        rows = [_row("o1", "2026-01-05", [1.0], 1.0, baseline=True,
                     feature="15:31:00")]
        with self.assertRaisesRegex(ValueError, "leakage"):
            prepare(rows, TRAIN_END, VALIDATION_END)

    def test_rejects_outcome_not_after_decision(self):
        rows = [_row("o1", "2026-01-05", [1.0], 1.0, baseline=True,
                     outcome="15:30:00")]
        with self.assertRaisesRegex(ValueError, "leakage"):
            prepare(rows, TRAIN_END, VALIDATION_END)

    def test_rejects_unknown_state(self):
        rows = [_row("o1", "2026-01-05", [1.0], 1.0, state="skipped",
                     baseline=True)]
        with self.assertRaisesRegex(ValueError, "unknown state"):
            prepare(rows, TRAIN_END, VALIDATION_END)

    def test_rejects_nonfinite_or_empty_features(self):
        for features in ([], [float("nan")]):
            rows = [_row("o1", "2026-01-05", features, 1.0, baseline=True)]
            with self.assertRaisesRegex(ValueError, "invalid features"):
                prepare(rows, TRAIN_END, VALIDATION_END)

    def test_requires_exactly_one_baseline(self):
        for marks in ((False, False), (True, True)):
            rows = [_row("o1", "2026-01-05", [1.0], 1.0, baseline=marks[0]),
                    _row("o1", "2026-01-05", [2.0], 1.0, baseline=marks[1])]
            with self.assertRaisesRegex(ValueError, "one baseline"):
                prepare(rows, TRAIN_END, VALIDATION_END)

    def test_rejects_invalid_split(self):
        with self.assertRaisesRegex(ValueError, "invalid split"):
            prepare([], VALIDATION_END, TRAIN_END)

    def test_purges_outcomes_crossing_phase_boundary(self):
        # Decision in train, outcome lands past train_end: must be purged.
        rows = [_row("o1", "2026-01-31", [1.0], 1.0, baseline=True,
                     decision="23:00:00", outcome="23:59:00")]
        rows[0]["outcome_at"] = "2026-02-01T00:30:00+00:00"
        cohorts, purged = prepare(rows, TRAIN_END, VALIDATION_END)
        self.assertEqual(purged, 1)
        self.assertEqual(sum(len(v) for v in cohorts.values()), 0)

    def test_assigns_phases_by_decision_time(self):
        rows = (_group("a", "2026-01-10") + _group("b", "2026-02-10")
                + _group("c", "2026-03-10"))
        cohorts, purged = prepare(rows, TRAIN_END, VALIDATION_END)
        self.assertEqual(purged, 0)
        self.assertEqual([len(cohorts[k]) for k in ("train", "validation", "holdout")],
                         [1, 1, 1])


class ValueTests(unittest.TestCase):
    def test_state_value_mapping(self):
        self.assertIsNone(value({"state": "unresolved"}))
        self.assertEqual(value({"state": "abstain"}), 0.0)
        self.assertEqual(value({"state": "missed_fill"}), 0.0)
        self.assertEqual(value({"state": "filled", "net_usd": 12.5}), 12.5)


class EvaluateTests(unittest.TestCase):
    def test_unresolved_selection_blocks_completeness(self):
        groups = [[_row("o1", "2026-01-05", [1.0], state="unresolved",
                        baseline=True)]]
        report = evaluate(groups, lambda g: g[0])
        self.assertEqual(report["unresolved"], 1)
        self.assertIsNone(report["net_usd"])

    def test_abstain_counts_without_blocking_completeness(self):
        groups = [[_row("o1", "2026-01-05", [1.0], state="abstain",
                        baseline=True)],
                  [_row("o2", "2026-01-06", [1.0], 25.0, baseline=True)]]
        report = evaluate(groups, lambda g: g[0])
        self.assertEqual(report["entry_screen_abstentions"], 1)
        self.assertEqual(report["unresolved"], 0)
        self.assertEqual(report["net_usd"], 25.0)
        self.assertEqual(report["selected"], 2)

    def test_no_trade_counts_zero(self):
        groups = [[_row("o1", "2026-01-05", [1.0], -50.0, baseline=True)]]
        report = evaluate(groups, lambda g: None)
        self.assertEqual(report["selected"], 0)
        self.assertEqual(report["net_usd"], 0.0)


class RunTests(unittest.TestCase):
    def test_insufficient_data_blocks_promotion(self):
        rows = _group("o1", "2026-01-05")
        result = run(rows, TRAIN_END, VALIDATION_END)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["promotion"], "blocked")

    def test_full_run_is_research_only_and_complete(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = run(_dataset(), TRAIN_END, VALIDATION_END)
        self.assertEqual(result["status"], "research_only")
        self.assertEqual(result["promotion"], "blocked")
        self.assertEqual(result["purged"], 0)
        self.assertEqual(result["unresolved_training_rows"], 0)
        self.assertEqual(set(result["arms"]),
                         {"reference", "no_trade", "ridge", "mlp", "lightgbm"})
        for arm in result["arms"].values():
            for phase in ("validation", "holdout"):
                report = arm[phase]
                self.assertEqual(report["opportunities"], 5)
                self.assertEqual(report["unresolved"], 0)
                self.assertIsNotNone(report["net_usd"])
        # Reference always takes the baseline (+$60 per opportunity).
        self.assertEqual(result["arms"]["reference"]["holdout"]["net_usd"], 300.0)
        self.assertEqual(result["arms"]["no_trade"]["holdout"]["net_usd"], 0.0)
        self.assertEqual(set(result["probability_diagnostics"]),
                         {"profit", "fill_proxy"})
        for label in ("profit", "fill_proxy"):
            for phase in ("validation", "holdout"):
                diag = result["probability_diagnostics"][label][phase]
                self.assertEqual(diag["rows"], 10)
                self.assertGreaterEqual(diag["brier"], 0.0)


if __name__ == "__main__":
    unittest.main()
