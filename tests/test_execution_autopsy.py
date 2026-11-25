import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from execution_autopsy import (build_report, decompose_trips, nearest_mid,
                               parse_fills, read_events, round_trips,
                               structural_costs, _quote_rows)

CALL = "SPY261127C00703000"


def quote_event(at, bid, ask, *, symbol=CALL, right="call", quality="fresh",
                theta=-0.5, iv=0.2):
    return {"kind": "option_chain_quote", "candidate_id": "c",
            "observed_at": at, "source_at": at,
            "payload": {"contract": {"symbol": symbol, "type": right},
                        "quality": quality,
                        "snapshot": {"latestQuote": {"bp": bid, "ap": ask},
                                     "greeks": {"theta": theta},
                                     "impliedVolatility": iv}}}


def fill_event(at, side, price, *, symbol=CALL, qty="1"):
    return {"kind": "account_activity", "candidate_id": None,
            "observed_at": at, "source_at": at,
            "payload": {"activity_type": "FILL", "symbol": symbol,
                        "side": side, "qty": qty, "price": str(price),
                        "transaction_time": at}}


def sell_decision_event(at, reason, bid):
    return {"kind": "sell_decision", "candidate_id": "c", "observed_at": at,
            "source_at": None,
            "payload": {"exit_reason": reason, "option_bid_at_decision": bid}}


class QuoteRowTests(unittest.TestCase):
    def test_filters_stale_and_crossed_quotes(self):
        events = [quote_event("2026-11-24T15:00:00+00:00", 6.0, 6.2),
                  quote_event("2026-11-24T15:01:00+00:00", 6.0, 6.2,
                              quality="stale"),
                  quote_event("2026-11-24T15:02:00+00:00", 6.3, 6.1),
                  quote_event("2026-11-24T15:03:00+00:00", 0.0, 6.2)]
        rows = _quote_rows(events)
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["mid"], 6.1)
        self.assertAlmostEqual(rows[0]["spread_pct"], 0.2 / 6.1)


class StructuralTests(unittest.TestCase):
    def test_spread_and_theta_summary(self):
        events = [quote_event("2026-11-24T15:00:00+00:00", 6.0, 6.2),
                  quote_event("2026-11-24T15:01:00+00:00", 4.0, 4.4,
                              right="put", theta=-0.4),
                  quote_event("2026-11-25T15:00:00+00:00", 6.0, 6.2)]
        out = structural_costs(events)
        self.assertEqual(out["usable_quotes"], 3)
        self.assertEqual(out["days"], ["2026-11-24", "2026-11-25"])
        self.assertEqual(out["by_right"]["put"]["quotes"], 1)
        self.assertAlmostEqual(out["by_right"]["put"]
                               ["spread_pct_quartiles"][1], 0.4 / 4.2)
        self.assertEqual(out["theta"]["quotes_with_greeks"], 3)
        self.assertAlmostEqual(out["theta"]["median_daily_decay_pct_of_mid"],
                               0.5 / 6.1)
        self.assertAlmostEqual(out["median_implied_vol"], 0.2)

    def test_empty_is_safe(self):
        self.assertEqual(structural_costs([]), {"usable_quotes": 0})


class FillPairingTests(unittest.TestCase):
    def test_fifo_pairs_and_equity_exclusion(self):
        fills = parse_fills([
            fill_event("2026-11-24T15:01:00+00:00", "buy", 6.34),
            fill_event("2026-11-24T15:02:00+00:00", "buy", 6.58),
            fill_event("2026-11-23T15:00:00+00:00", "buy", 721.0,
                       symbol="SPY"),
            fill_event("2026-11-24T15:10:00+00:00", "sell", 6.06),
            fill_event("2026-11-24T15:12:00+00:00", "sell", 5.22)])
        trips, counts = round_trips(fills)
        self.assertEqual(counts["equity_fills_excluded"], 1)
        self.assertEqual(counts["open_option_qty"], 0)
        self.assertEqual(counts["orphan_sell_qty"], 0)
        self.assertEqual(len(trips), 2)
        self.assertEqual((trips[0]["entry_price"], trips[0]["exit_price"]),
                         (6.34, 6.06))
        self.assertEqual((trips[1]["entry_price"], trips[1]["exit_price"]),
                         (6.58, 5.22))

    def test_partial_fill_splits_lot(self):
        fills = parse_fills([
            fill_event("2026-11-24T15:01:00+00:00", "buy", 6.0, qty="2"),
            fill_event("2026-11-24T15:05:00+00:00", "sell", 6.5, qty="1")])
        trips, counts = round_trips(fills)
        self.assertEqual(len(trips), 1)
        self.assertEqual(trips[0]["qty"], 1.0)
        self.assertEqual(counts["open_option_qty"], 1.0)


class NearestMidTests(unittest.TestCase):
    def test_age_window_enforced(self):
        rows = _quote_rows([quote_event("2026-11-24T15:00:00+00:00", 6.0, 6.2)])
        when = datetime(2026, 11, 24, 15, 1, 0, tzinfo=timezone.utc)
        mid, age = nearest_mid(rows, CALL, when)
        self.assertAlmostEqual(mid, 6.1)
        self.assertAlmostEqual(age, 60.0)
        far = datetime(2026, 11, 24, 15, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(nearest_mid(rows, CALL, far), (None, None))
        self.assertEqual(nearest_mid(rows, "SPY261127P00650000", when),
                         (None, None))


class DecompositionTests(unittest.TestCase):
    def test_pnl_equals_mid_move_minus_slippage(self):
        quotes = _quote_rows([
            quote_event("2026-11-24T15:01:00+00:00", 6.3, 6.5),   # mid 6.40
            quote_event("2026-11-24T15:10:00+00:00", 6.1, 6.3)])  # mid 6.20
        fills = parse_fills([
            fill_event("2026-11-24T15:01:05+00:00", "buy", 6.50),
            fill_event("2026-11-24T15:10:05+00:00", "sell", 6.06)])
        trips, _ = round_trips(fills)
        decisions = [sell_decision_event("2026-11-24T15:09:30+00:00",
                                         "option_quote_stale", 6.36)]
        rows = decompose_trips(trips, quotes,
                               [{"at": datetime.fromisoformat(d["observed_at"]),
                                 "exit_reason": d["payload"]["exit_reason"],
                                 "bid_at_decision":
                                     d["payload"]["option_bid_at_decision"]}
                                for d in decisions])
        row = rows[0]
        self.assertEqual(row["pnl_dollars"], -44.0)
        self.assertEqual(row["mid_move_dollars"], -20.0)
        self.assertEqual(row["entry_slippage_dollars"], 10.0)
        self.assertEqual(row["exit_slippage_dollars"], 14.0)
        self.assertEqual(row["pnl_dollars"],
                         row["mid_move_dollars"] - row["entry_slippage_dollars"]
                         - row["exit_slippage_dollars"])
        self.assertEqual(row["exit_reason"], "option_quote_stale")
        self.assertEqual(row["exit_fill_minus_decision_bid_dollars"], -30.0)

    def test_missing_quotes_skip_decomposition(self):
        fills = parse_fills([
            fill_event("2026-11-24T15:01:05+00:00", "buy", 6.50),
            fill_event("2026-11-24T15:10:05+00:00", "sell", 6.06)])
        trips, _ = round_trips(fills)
        row = decompose_trips(trips, [], [])[0]
        self.assertIsNone(row["entry_mid"])
        self.assertNotIn("mid_move_dollars", row)
        self.assertNotIn("exit_reason", row)


class ReadEventsAndReportTests(unittest.TestCase):
    @staticmethod
    def _ledger(path, events):
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE evidence (event_id TEXT PRIMARY KEY, "
                   "component TEXT NOT NULL, kind TEXT NOT NULL, "
                   "candidate_id TEXT, observed_at TEXT NOT NULL, "
                   "source_at TEXT, source TEXT NOT NULL, "
                   "payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL)")
        for index, event in enumerate(events):
            db.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?)",
                       (f"e{index}", "test", event["kind"],
                        event["candidate_id"], event["observed_at"],
                        event["source_at"], "test",
                        json.dumps(event["payload"]), "x"))
        db.commit()
        db.close()

    def test_read_events_filters_kinds_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "options.sqlite"
            self._ledger(path, [quote_event("2026-11-24T15:00:00+00:00",
                                            6.0, 6.2),
                                fill_event("2026-11-24T15:01:00+00:00",
                                           "buy", 6.34)])
            events = read_events(path, ("option_chain_quote",))
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["kind"], "option_chain_quote")
            self.assertEqual(events[0]["payload"]["quality"], "fresh")

    def test_build_report_end_to_end(self):
        option_events = [quote_event("2026-11-24T15:01:00+00:00", 6.3, 6.5),
                         quote_event("2026-11-24T15:10:00+00:00", 6.1, 6.3)]
        forward_events = [
            fill_event("2026-11-24T15:01:05+00:00", "buy", 6.50),
            fill_event("2026-11-24T15:10:05+00:00", "sell", 6.06),
            sell_decision_event("2026-11-24T15:09:30+00:00",
                                "option_quote_stale", 6.36)]
        report = build_report(option_events, forward_events,
                              now=datetime(2026, 11, 25,
                                           tzinfo=timezone.utc))
        self.assertEqual(report["schema"], "dt-execution-autopsy-v1")
        self.assertEqual(report["fills"]["round_trips"], 1)
        self.assertEqual(report["fills"]["total_pnl_dollars"], -44.0)
        self.assertEqual(report["fills"]["total_entry_slippage_dollars"], 10.0)
        self.assertEqual(report["fills"]["total_exit_slippage_dollars"], 14.0)
        self.assertEqual(report["structural"]["usable_quotes"], 2)
        self.assertIn("blocked", report["promotion"])
        self.assertNotIn("decisions", report)


if __name__ == "__main__":
    unittest.main()
