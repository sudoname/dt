"""Tests for the point-in-time ML dataset builder. No network."""
import csv
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from option_ml_dataset import (FEATURE_NAMES, TARGET_NAMES, build_day, cohort,
                               contract_features, parse_occ,
                               presignal_option_features, run,
                               signal_bar_index, targets_from_outcome)

SIGNAL = datetime(2026, 11, 24, 14, 50, tzinfo=timezone.utc)
SYMBOL = "SPY261125C00718000"
SYMBOL_PUT = "SPY261125P00718000"
PLAN = {"day": "2026-11-24", "direction": "call", "spot": 718.05,
        "signal_at": "2026-11-24T14:50:00Z",
        "session_open_utc": "2026-11-24T14:30:00Z",
        "session_close_utc": "2026-11-24T21:00:00Z",
        "expiries": ["2026-11-25"], "strikes": [718],
        "contracts": [SYMBOL, SYMBOL_PUT]}
OPEN_AT = datetime(2026, 11, 24, 14, 30, tzinfo=timezone.utc)


def _spy_session(n=390):
    return [{"o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0, "v": 10.0}
            for _ in range(n)]


def _prints(*pairs):
    return {SYMBOL: [{"t": SIGNAL + timedelta(seconds=s), "p": p}
                     for s, p in pairs]}


def _bars(closes, start_minute=15):
    return {SYMBOL: [{"t": OPEN_AT + timedelta(minutes=start_minute + i),
                      "c": c} for i, c in enumerate(closes)]}


class ParseOccTests(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(parse_occ(SYMBOL), (date(2026, 11, 25), "C", 718.0))
        self.assertEqual(parse_occ("SPY261125P00717500"),
                         (date(2026, 11, 25), "P", 717.5))

    def test_rejects_non_occ(self):
        for bad in ("SPY", "spy261125C00718000", "SPY261125X00718000"):
            with self.assertRaises(ValueError):
                parse_occ(bad)


class CohortTests(unittest.TestCase):
    def test_protocol_boundaries(self):
        self.assertEqual(cohort("2024-12-31"), "train")
        self.assertEqual(cohort("2025-01-01"), "validation")
        self.assertEqual(cohort("2025-12-31"), "validation")
        self.assertEqual(cohort("2026-01-01"), "holdout")


class SignalBarIndexTests(unittest.TestCase):
    def test_signal_is_close_of_prior_bar(self):
        self.assertEqual(signal_bar_index(PLAN), 19)
        later = dict(PLAN, signal_at="2026-11-24T15:00:00Z")
        self.assertEqual(signal_bar_index(later), 29)


class PresignalFeatureTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(presignal_option_features([], SIGNAL, 718.05),
                         (0, 0.0, 0.0))

    def test_only_fully_closed_bars_count(self):
        bars = [{"t": SIGNAL - timedelta(seconds=120), "c": 2.0},
                {"t": SIGNAL - timedelta(seconds=60), "c": 2.5},
                {"t": SIGNAL, "c": 9.9}]  # closes AT signal+60s: excluded
        count, premium, rng = presignal_option_features(bars, SIGNAL, 718.05)
        self.assertEqual(count, 2)
        self.assertAlmostEqual(premium, 100.0 * 2.5 / 718.05)
        self.assertAlmostEqual(rng, (2.5 - 2.0) / 2.5)

    def test_zero_last_close_guards_range(self):
        bars = [{"t": SIGNAL - timedelta(seconds=60), "c": 0.0}]
        self.assertEqual(presignal_option_features(bars, SIGNAL, 718.05),
                         (1, 0.0, 0.0))


class ContractFeatureTests(unittest.TestCase):
    def test_vector_values_and_length(self):
        import math
        option_bars = _bars([2.0] * 375)[SYMBOL]  # bars 15..19 pre-signal
        row = contract_features(SYMBOL, PLAN, _spy_session(), option_bars)
        self.assertEqual(len(row), len(FEATURE_NAMES))
        named = dict(zip(FEATURE_NAMES, row))
        self.assertEqual(named["direction_call"], 1.0)
        self.assertAlmostEqual(named["strike_distance_bps"],
                               10000 * math.log(718 / 718.05))
        self.assertAlmostEqual(named["abs_strike_distance_bps"],
                               -named["strike_distance_bps"])
        self.assertEqual(named["days_to_expiry"], 1.0)
        self.assertEqual(named["presignal_bar_count"], 5.0)
        self.assertAlmostEqual(named["presignal_premium_pct"],
                               100 * 2.0 / 718.05)
        self.assertEqual(named["presignal_range_pct"], 0.0)

    def test_put_contract_and_no_option_bars(self):
        plan = dict(PLAN, direction="put")
        row = contract_features(SYMBOL_PUT, plan, _spy_session(), [])
        named = dict(zip(FEATURE_NAMES, row))
        self.assertEqual(named["direction_call"], 0.0)
        self.assertEqual(named["presignal_bar_count"], 0.0)
        self.assertEqual(named["presignal_premium_pct"], 0.0)

    def test_incomplete_spy_session_raises(self):
        with self.assertRaises(ValueError):
            contract_features(SYMBOL, PLAN, _spy_session(10), [])


class TargetTests(unittest.TestCase):
    def test_unresolved_and_no_evidence_are_all_none(self):
        for state in ("unresolved", "no_evidence"):
            targets = targets_from_outcome({"state": state})
            self.assertEqual(set(targets), set(TARGET_NAMES))
            self.assertTrue(all(v is None for v in targets.values()))

    def test_missed_fill_and_abstain_are_zero_value_unfilled(self):
        for state in ("missed_fill", "abstain"):
            targets = targets_from_outcome({"state": state})
            self.assertEqual(targets["filled"], 0)
            self.assertEqual(targets["decision_value_usd"], 0.0)
            for name in TARGET_NAMES[2:]:
                self.assertIsNone(targets[name])

    def test_filled_profit(self):
        targets = targets_from_outcome(
            {"state": "filled", "entry_limit": 2.03,
             "exit_reason": "take_profit",
             "modeled_after_assumed_cost_dollars": 111.76})
        self.assertEqual(targets["filled"], 1)
        self.assertEqual(targets["decision_value_usd"], 111.76)
        self.assertEqual(targets["net_usd_if_filled"], 111.76)
        self.assertAlmostEqual(targets["net_return_pct_if_filled"],
                               111.76 / 203.0, places=6)
        self.assertEqual(targets["profitable_if_filled"], 1)
        self.assertEqual(targets["take_profit_if_filled"], 1)
        self.assertEqual(targets["large_loss_if_filled"], 0)

    def test_filled_large_loss(self):
        targets = targets_from_outcome(
            {"state": "filled", "entry_limit": 2.03,
             "exit_reason": "trailing_stop",
             "modeled_after_assumed_cost_dollars": -60.0})
        self.assertEqual(targets["profitable_if_filled"], 0)
        self.assertEqual(targets["take_profit_if_filled"], 0)
        self.assertEqual(targets["large_loss_if_filled"], 1)  # -29.6% <= -25%


def _write_day(day_dir, plan, bars, trades):
    day_dir.mkdir(parents=True)
    (day_dir / "plan.json").write_text(json.dumps(plan))
    with (day_dir / "bars.csv").open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(("symbol", "t", "o", "h", "l", "c", "v", "n", "vw"))
        for sym, rows in bars.items():
            for b in rows:
                t = b["t"].isoformat().replace("+00:00", "Z")
                w.writerow((sym, t, b["c"], b["c"], b["c"], b["c"], 1, 1, ""))
    with (day_dir / "trades.csv").open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(("symbol", "t", "p", "s", "x", "c"))
        for sym, rows in trades.items():
            for p in rows:
                t = p["t"].isoformat().replace("+00:00", "Z")
                w.writerow((sym, t, p["p"], 1, "A", '"I"'))


def _write_spy_csv(path, day):
    open_utc = datetime(day.year, day.month, day.day, 14, 30,
                        tzinfo=timezone.utc)
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=("iminu", "popn", "phgh",
                                           "plow", "pcls", "pvol"))
        w.writeheader()
        for i in range(390):
            t = open_utc + timedelta(minutes=i)
            w.writerow({"iminu": t.strftime("%Y%m%d%H%M%S"), "popn": 100.0,
                        "phgh": 100.5, "plow": 99.5, "pcls": 100.0,
                        "pvol": 10})


class BuildDayTests(unittest.TestCase):
    def test_rows_cover_all_contracts_with_friction_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            day_dir = Path(tmp) / "2026-11-24"
            _write_day(day_dir, PLAN, _bars([2.0] * 375),
                       _prints((1, 2.0), (10, 1.90)))
            rows = build_day(day_dir, _spy_session())
        self.assertEqual([r["symbol"] for r in rows],
                         [SYMBOL, SYMBOL_PUT])
        filled, never = rows
        self.assertEqual(filled["state"], "filled")
        self.assertEqual(filled["cohort"], "holdout")
        self.assertEqual(filled["entry_limit"], 2.03)
        self.assertEqual(len(filled["features"]), len(FEATURE_NAMES))
        self.assertEqual(filled["targets"]["filled"], 1)
        by_friction = filled["decision_value_usd_by_friction"]
        self.assertEqual(set(by_friction), {"1.0", "1.25", "1.5", "2.0"})
        self.assertTrue(all(isinstance(v, float)
                            for v in by_friction.values()))
        self.assertEqual(filled["targets"]["decision_value_usd"],
                         by_friction["1.0"])
        # Costs only grow with friction.
        ordered = [by_friction[k] for k in ("1.0", "1.25", "1.5", "2.0")]
        self.assertEqual(ordered, sorted(ordered, reverse=True))
        self.assertEqual(never["state"], "no_evidence")
        self.assertTrue(all(v is None
                            for v in never["targets"].values()))
        self.assertIsNone(
            never["decision_value_usd_by_friction"]["1.0"])
        self.assertEqual(len(never["features"]), len(FEATURE_NAMES))


class RunTests(unittest.TestCase):
    def test_accounts_for_every_day_and_missing_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            archive = tmp / "arch"
            _write_day(archive / "options" / "2026-11-24", PLAN,
                       _bars([2.0] * 375), _prints((1, 2.0), (10, 1.90)))
            (archive / "state.json").write_text(json.dumps(
                {"schema": 1, "tasks": {
                    "2026-11-24": {"status": "done"},
                    "2026-11-23": {"status": "no_signal"},
                    "2026-11-20": {"status": "done"}}}))  # no SPY session
            spy_csv = tmp / "spy.csv"
            _write_spy_csv(spy_csv, date(2026, 11, 24))
            out = tmp / "ml.jsonl"
            summary = run(archive, [spy_csv], out, log=lambda *a, **k: None)
            lines = [json.loads(line)
                     for line in out.read_text().splitlines()]
        self.assertEqual(summary["days"], {"done": 2, "no_signal": 1})
        self.assertEqual(summary["days_missing_spy_session"], ["2026-11-20"])
        self.assertEqual(summary["rows"], 2)
        self.assertEqual(summary["by_cohort_state"],
                         {"holdout:filled": 1, "holdout:no_evidence": 1})
        self.assertEqual(summary["features"], list(FEATURE_NAMES))
        self.assertEqual(summary["targets"], list(TARGET_NAMES))
        self.assertEqual(len(lines), 2)
        self.assertEqual({row["day"] for row in lines}, {"2026-11-24"})


if __name__ == "__main__":
    unittest.main()
