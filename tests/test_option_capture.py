import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from forward_capture import Ledger
from option_capture import Capture, CaptureConfig, ReadOnlyAlpaca, quality
from paper_status import status
from tests.test_paper_service import NOW, bars


def contract(expiry, strike, right):
    day = expiry.replace("-", "")[2:]
    symbol = f"SPY{day}{'C' if right == 'call' else 'P'}{round(strike*1000):08d}"
    return {"symbol": symbol, "underlying_symbol": "SPY", "type": right,
            "expiration_date": expiry, "strike_price": str(strike),
            "status": "active", "tradable": True, "multiplier": "100"}


class Feed:
    def __init__(self):
        self.now = NOW
        self.calls = []
        self.omit = None
        self.contracts = [contract(expiry, strike, right)
            for expiry in ("2026-11-23", "2026-11-25", "2026-11-27")
            for strike in (100, 101, 102, 103)
            for right in ("call", "put")]

    def __call__(self, method, url, body, missing_ok):
        self.calls.append((method, url))
        assert method == "GET" and body is None
        parsed = urlparse(url)
        if parsed.path == "/v2/stocks/bars":
            return {"bars": {"SPY": bars()}, "next_page_token": None}
        if parsed.path == "/v2/stocks/SPY/quotes/latest":
            return {"quote": {"t": (self.now - timedelta(seconds=2)).isoformat(),
                              "bp": 100.98, "ap": 101.02}}
        if parsed.path == "/v2/options/contracts":
            return {"option_contracts": self.contracts, "next_page_token": None}
        if parsed.path == "/v1beta1/options/snapshots":
            symbols = parse_qs(parsed.query)["symbols"][0].split(",")
            return {"snapshots": {s: {"latestQuote": {
                "t": (self.now - timedelta(seconds=2)).isoformat(),
                "bp": 1.12, "ap": 1.20, "bs": 50, "as": 50},
                "greeks": {"delta": .5 if "C" in s else -.5,
                            "gamma": .02, "theta": -.08},
                "impliedVolatility": .25} for s in symbols if s != self.omit},
                "next_page_token": None}
        raise AssertionError(url)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "quotes.sqlite"
        self.ledger = Ledger(self.path)
        self.feed = Feed()
        self.api = ReadOnlyAlpaca("paper-key", "paper-secret", self.feed)
        self.capture = Capture(self.api, self.ledger, CaptureConfig(),
                               clock=lambda: self.feed.now)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def test_freezes_both_rights_multiple_strikes_and_expiries(self):
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        plan, done = self.capture.get_plan("SPY:2026-11-23:orb")
        self.assertIsNone(done)
        self.assertEqual(len(plan["contracts"]), 12)
        self.assertEqual({c["type"] for c in plan["contracts"]}, {"call", "put"})
        self.assertEqual(len({c["expiration_date"] for c in plan["contracts"]}), 2)
        self.assertEqual(len([r for r in self.ledger.rows(component="scanner")
                              if r["kind"] == "option_chain_quote"]), 12)
        self.feed.now += timedelta(seconds=15)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        self.assertEqual(sum("/v2/options/contracts" in url for _, url in self.feed.calls), 1)
        self.assertTrue(all(method == "GET" for method, _ in self.feed.calls))

    def test_zero_dte_straddle_frozen_at_atm_and_quoted(self):
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        straddle = plan["straddle_contracts"]
        self.assertEqual(len(straddle), 2)
        self.assertEqual({c["type"] for c in straddle}, {"call", "put"})
        self.assertEqual({c["expiration_date"] for c in straddle},
                         {"2026-11-23"})
        self.assertEqual({c["strike_price"] for c in straddle}, {101})
        quotes = [r for r in self.ledger.rows(component="scanner")
                  if r["kind"] == "straddle_quote"]
        self.assertEqual(len(quotes), 2)
        for row in quotes:
            self.assertEqual(row["payload"]["quality"], "fresh")
            self.assertEqual(row["payload"]["spot_at_selection"], 101.0)
            self.assertEqual(row["payload"]["signal_at"], plan["signal_at"])

    def test_missing_zero_dte_is_a_gap_and_capture_continues(self):
        self.feed.contracts = [c for c in self.feed.contracts
                               if c["expiration_date"] != "2026-11-23"]
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        self.assertEqual(plan["straddle_contracts"], [])
        self.assertEqual(len(plan["contracts"]), 12)
        rows = self.ledger.rows(component="scanner")
        gaps = [r for r in rows if r["kind"] == "capture_gap" and
                r["payload"]["stage"] == "straddle_universe"]
        self.assertEqual(len(gaps), 1)
        self.assertFalse([r for r in rows if r["kind"] == "straddle_quote"])

    def test_plan_without_straddle_key_still_polls(self):
        self.capture.step()
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        del plan["straddle_contracts"]
        self.capture.db.execute(
            "UPDATE option_capture_plans SET plan_json=? WHERE candidate_id=?",
            (json.dumps(plan, sort_keys=True), "SPY:2026-11-23:orb"))
        self.capture.db.commit()
        self.feed.now += timedelta(seconds=15)
        self.capture = Capture(self.api, self.ledger, CaptureConfig(),
                               clock=lambda: self.feed.now)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        self.assertEqual(len([r for r in self.ledger.rows(component="scanner")
                              if r["kind"] == "straddle_quote"]), 2)

    def test_missing_contract_is_recorded_and_restarts_use_frozen_universe(self):
        self.capture.step()
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        self.feed.omit = plan["contracts"][0]["symbol"]
        self.feed.now += timedelta(seconds=15)
        self.capture = Capture(self.api, self.ledger, CaptureConfig(),
                               clock=lambda: self.feed.now)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        missing = [r for r in self.ledger.rows(component="scanner")
                   if r["kind"] == "option_chain_quote" and
                   r["payload"]["quality"] == "missing"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["payload"]["contract"]["symbol"], self.feed.omit)

    def test_late_restart_is_incomplete_not_invented_horizon_mark(self):
        self.capture.step()
        self.feed.now = self.feed.now.replace(hour=20, minute=46)
        self.assertEqual(self.capture.step(), "capture_incomplete")
        self.assertEqual(self.capture.step(), "capture_incomplete")
        events = [r["kind"] for r in self.ledger.rows(component="scanner")]
        self.assertIn("capture_incomplete", events)

    def test_keeps_quotes_after_horizon_through_exit_boundary(self):
        self.capture.step()
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        deadline = datetime.fromisoformat(plan["deadline"])
        self.feed.now = deadline - timedelta(seconds=5)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        self.feed.now = deadline + timedelta(seconds=10)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        self.feed.now = datetime.fromisoformat(plan["exit_capture_until"]) - timedelta(seconds=5)
        self.assertEqual(self.capture.step(), "snapshot_recorded")
        self.feed.now += timedelta(seconds=10)
        self.assertEqual(self.capture.step(), "capture_complete")
        self.assertEqual(len([r for r in self.ledger.rows(component="scanner")
                              if r["kind"] == "option_chain_quote"]), 48)

    def test_get_only_path_and_future_quote(self):
        with self.assertRaises(ValueError):
            self.api.get("https://api.alpaca.markets", "/v2/orders", {})
        state, source, lag = quality({"bp": 1, "ap": 1.1,
             "t": (NOW + timedelta(minutes=1)).isoformat()}, NOW, 30)
        self.assertEqual((state, source), ("future_quote", None))

    def test_capture_health_probe_rejects_stale_and_gap_states(self):
        self.ledger.db.execute("INSERT INTO meta VALUES ('capture_heartbeat',?)",
                               (NOW.isoformat(),))
        self.ledger.db.execute("INSERT INTO meta VALUES ('capture_health','snapshot_recorded')")
        self.ledger.db.commit()
        self.assertTrue(status(self.path, now=NOW, prefix="capture")["healthy"])
        self.assertFalse(status(self.path, now=NOW + timedelta(minutes=2),
                                prefix="capture")["healthy"])
        self.ledger.db.execute("UPDATE meta SET value='option_snapshot_unavailable' "
                               "WHERE key='capture_health'")
        self.ledger.db.commit()
        self.assertFalse(status(self.path, now=NOW, prefix="capture")["healthy"])


if __name__ == "__main__":
    unittest.main()
