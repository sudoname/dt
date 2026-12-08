"""Tests for the historical option execution simulator. No network."""
import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from option_execution_sim import (FRICTIONS, _ts, assumed_spread, run,
                                  simulate, simulate_day)

SIGNAL = datetime(2026, 11, 24, 14, 50, tzinfo=timezone.utc)
SYMBOL = "SPY261125C00718000"
PLAN = {"day": "2026-11-24", "direction": "call", "spot": 718.05,
        "signal_at": "2026-11-24T14:50:00Z",
        "session_open_utc": "2026-11-24T14:30:00Z",
        "session_close_utc": "2026-11-24T21:00:00Z",
        "expiries": ["2026-11-25"], "strikes": [718],
        "contracts": [SYMBOL]}


def _prints(*pairs):
    return {SYMBOL: [{"t": SIGNAL + timedelta(seconds=s), "p": p}
                     for s, p in pairs]}


def _bars(closes, start_minute=21, step=1):
    """Minute bars; bar i starts at open+start_minute+i*step minutes."""
    open_at = datetime(2026, 11, 24, 14, 30, tzinfo=timezone.utc)
    return {SYMBOL: [
        {"t": open_at + timedelta(minutes=start_minute + i * step), "c": c}
        for i, c in enumerate(closes)]}


def _to_close(c, last=389):
    """Flat closes from bar 21 through bar `last` (389 = 15:59 ET)."""
    return _bars([c] * (last - 21 + 1))


class SpreadAndParseTests(unittest.TestCase):
    def test_assumed_spread_floor_and_scaling(self):
        self.assertAlmostEqual(assumed_spread(1.0, 1.0), 0.02)
        self.assertAlmostEqual(assumed_spread(10.0, 1.0), 0.14)
        self.assertAlmostEqual(assumed_spread(10.0, 2.0), 0.28)

    def test_ts_handles_nanoseconds_and_z(self):
        t = _ts("2026-11-24T14:50:12.467365039Z")
        self.assertEqual(t.microsecond, 467365)
        self.assertEqual(t.tzinfo, timezone.utc)
        self.assertEqual(_ts("2026-11-24T14:30:00Z").hour, 14)


class EntryTests(unittest.TestCase):
    def test_no_evidence(self):
        out = simulate(PLAN, {}, {}, SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("no_evidence", "never_traded"))

    def test_prints_before_signal_do_not_count(self):
        trades = {SYMBOL: [{"t": SIGNAL - timedelta(seconds=1), "p": 2.0}]}
        out = simulate(PLAN, _to_close(2.0), trades, SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("unresolved", "entry_evidence_missing"))

    def test_wide_assumed_spread_blocks_entry(self):
        out = simulate(PLAN, {}, _prints((1, 0.10), (5, 0.10)), SYMBOL,
                       friction=2.0)
        self.assertEqual((out["state"], out["reason"]),
                         ("abstain", "entry_spread_blocked"))
        ok = simulate(PLAN, _to_close(0.10), _prints((1, 0.10), (5, 0.10)),
                      SYMBOL, friction=1.0)
        self.assertNotEqual(ok["state"], "abstain")

    def test_premium_cap_blocks_entry(self):
        out = simulate(PLAN, {}, _prints((1, 25.0), (5, 25.0)), SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("abstain", "entry_premium_blocked"))

    def test_single_print_is_thin_evidence(self):
        out = simulate(PLAN, {}, _prints((1, 2.0)), SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("unresolved", "entry_evidence_thin"))

    def test_prints_outside_entry_window_are_thin(self):
        out = simulate(PLAN, {}, _prints((1, 2.0), (95, 1.8)), SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("unresolved", "entry_evidence_thin"))

    def test_missed_fill_when_prints_stay_above_limit(self):
        # ref 2.00: half .014, ask0 2.014, limit 2.03; 2.05+.0144 > 2.03.
        out = simulate(PLAN, {}, _prints((1, 2.0), (10, 2.05), (20, 2.06)),
                       SYMBOL)
        self.assertEqual(out["state"], "missed_fill")
        self.assertEqual(out["entry_limit"], 2.03)
        self.assertEqual(out["modeled_after_assumed_cost_dollars"], 0.0)


class ExitTests(unittest.TestCase):
    TRADES = _prints((1, 2.0), (10, 1.90))  # fill: 1.90+.0133 <= 2.03

    def test_take_profit(self):
        closes = [2.0] * 5 + [3.2] + [3.2] * 363
        out = simulate(PLAN, _bars(closes), self.TRADES, SYMBOL)
        self.assertEqual((out["state"], out["exit_reason"]),
                         ("filled", "take_profit"))
        self.assertEqual(out["entry_limit"], 2.03)
        # bid = 3.2 - .0224; proxy = bid - .02; net = 100*(proxy-2.03) - 1
        self.assertEqual(out["modeled_after_assumed_cost_dollars"], 111.76)

    def test_trailing_stop_after_partial_rally(self):
        # peak bid ~2.34 (>=1.15*limit): 20% trail -> stop 1.87; drop to 1.5.
        closes = [2.0, 2.37, 1.52] + [1.52] * 366
        out = simulate(PLAN, _bars(closes), self.TRADES, SYMBOL)
        self.assertEqual((out["state"], out["exit_reason"]),
                         ("filled", "trailing_stop"))
        self.assertLess(out["modeled_after_assumed_cost_dollars"], 0)

    def test_end_of_day_exit(self):
        out = simulate(PLAN, _to_close(2.0), self.TRADES, SYMBOL)
        self.assertEqual((out["state"], out["exit_reason"]),
                         ("filled", "end_of_day"))

    def test_mid_path_bar_gap_is_unresolved(self):
        bars = _bars([2.0] * 30, step=15)  # 15-minute gaps > 600s
        out = simulate(PLAN, bars, self.TRADES, SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("unresolved", "exit_evidence_gap"))

    def test_bars_ending_early_are_unresolved(self):
        out = simulate(PLAN, _to_close(2.0, last=300), self.TRADES, SYMBOL)
        self.assertEqual((out["state"], out["reason"]),
                         ("unresolved", "exit_window_not_captured"))

    def test_friction_monotonicity(self):
        closes = [2.0] * 5 + [3.2] * 364
        nets = [simulate(PLAN, _bars(closes), self.TRADES, SYMBOL,
                         friction=f)["modeled_after_assumed_cost_dollars"]
                for f in FRICTIONS]
        self.assertEqual(nets, sorted(nets, reverse=True))
        self.assertLess(nets[-1], nets[0])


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


class ArchiveTests(unittest.TestCase):
    def test_simulate_day_covers_all_contracts_and_frictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            day_dir = Path(tmp) / "2026-11-24"
            _write_day(day_dir, PLAN, _to_close(2.0),
                       _prints((1, 2.0), (10, 1.90)))
            rows = simulate_day(day_dir)
        self.assertEqual(len(rows), len(PLAN["contracts"]) * len(FRICTIONS))
        self.assertEqual({r["day"] for r in rows}, {"2026-11-24"})
        self.assertEqual({r["direction"] for r in rows}, {"call"})
        self.assertEqual([r["friction"] for r in rows], list(FRICTIONS))

    def test_run_accounts_for_every_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "arch"
            _write_day(archive / "options" / "2026-11-24", PLAN,
                       _to_close(2.0), _prints((1, 2.0), (10, 1.90)))
            (archive / "state.json").write_text(json.dumps(
                {"schema": 1, "tasks": {
                    "2026-11-24": {"status": "done"},
                    "2026-11-23": {"status": "no_signal"},
                    "2026-11-25": {"status": "calendar_edge"}}}))
            out = Path(tmp) / "sim.jsonl"
            summary = run(archive, out, log=lambda *a, **k: None)
            lines = [json.loads(line)
                     for line in out.read_text().splitlines()]
        self.assertEqual(summary["days"], {"done": 1, "no_signal": 1,
                                           "calendar_edge": 1})
        self.assertEqual(summary["simulations"], len(FRICTIONS))
        self.assertEqual(len(lines), len(FRICTIONS))
        self.assertEqual(summary["by_friction_state"]["1.0:filled"], 1)


if __name__ == "__main__":
    unittest.main()
