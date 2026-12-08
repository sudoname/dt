"""Tests for the resumable historical option acquisition pipeline.

Everything runs against an injected transport and recorded sleeps; nothing
here touches the network, credentials, or a broker.
"""
import csv
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from historical_options_acquire import (acquire, breakout_signal,
                                        fetch_option_series, occ_symbol,
                                        plan_day)
from nn_forecast import ET

DAYS = ("2026-11-23", "2026-11-24", "2026-11-25")


def _bar(c=100.0, h=100.5, l=99.5):
    return {"o": 100.0, "h": h, "l": l, "c": c, "v": 1000.0}


def _session(signal=None):
    """390 flat bars; signal='call'/'put' breaks out at index 19."""
    bars = [_bar() for _ in range(390)]
    if signal == "call":
        bars[19] = _bar(c=101.0, h=101.2)
    elif signal == "put":
        bars[19] = _bar(c=99.0, l=98.8)
    return bars


def _write_csv(path, days):
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(("iminu", "idte", "itick", "pcls", "phgh", "plow",
                         "popn", "pvol"))
        for day, bars in days.items():
            anchor = date.fromisoformat(day)
            open_et = datetime(anchor.year, anchor.month, anchor.day,
                               9, 30, tzinfo=ET)
            for i, b in enumerate(bars):
                stamp = (open_et + timedelta(minutes=i)).astimezone(timezone.utc)
                writer.writerow((stamp.strftime("%Y%m%d%H%M%S"), 0, 0,
                                 b["c"], b["h"], b["l"], b["o"], b["v"]))


class SymbolAndSignalTests(unittest.TestCase):
    def test_occ_symbol_format(self):
        self.assertEqual(occ_symbol(date(2026, 11, 24), "C", 726),
                         "SPY261124C00726000")
        self.assertEqual(occ_symbol(date(2026, 11, 24), "P", 726.5),
                         "SPY261124P00726500")

    def test_occ_symbol_rejects_sub_millidollar_strike(self):
        with self.assertRaises(ValueError):
            occ_symbol(date(2026, 11, 24), "C", 726.0001)

    def test_breakout_signal_directions(self):
        self.assertEqual(breakout_signal(_session("call")),
                         (19, 101.0, "call"))
        self.assertEqual(breakout_signal(_session("put")), (19, 99.0, "put"))
        self.assertIsNone(breakout_signal(_session()))

    def test_breakout_checks_only_five_minute_grid(self):
        bars = _session()
        bars[21] = _bar(c=101.0, h=101.2)  # off-grid: 19, 24, 29, ...
        self.assertIsNone(breakout_signal(bars))


class PlanDayTests(unittest.TestCase):
    def test_plan_matches_live_universe_rule(self):
        plan = plan_day(DAYS[0], _session("call"), list(DAYS))
        self.assertEqual(plan["direction"], "call")
        self.assertEqual(plan["spot"], 101.0)
        self.assertEqual(plan["expiries"], ["2026-11-24", "2026-11-25"])
        self.assertEqual(plan["strikes"], [100, 101, 102])
        self.assertEqual(len(plan["contracts"]), 12)
        self.assertIn("SPY261124C00100000", plan["contracts"])
        self.assertIn("SPY261125P00102000", plan["contracts"])
        # Close of bar 19 is known one minute later: 09:50 ET = 14:50 UTC.
        self.assertEqual(plan["signal_at"], "2026-11-23T14:50:00Z")
        self.assertEqual(plan["session_open_utc"], "2026-11-23T14:30:00Z")
        self.assertEqual(plan["session_close_utc"], "2026-11-23T21:00:00Z")

    def test_no_signal_yields_none(self):
        self.assertIsNone(plan_day(DAYS[0], _session(), list(DAYS)))

    def test_calendar_edge_refuses_to_guess_expiries(self):
        self.assertIsNone(plan_day(DAYS[1], _session("call"), list(DAYS)))

    def test_expiry_window_excludes_far_sessions(self):
        calendar = ["2026-11-23", "2026-11-24", "2026-12-05"]
        self.assertIsNone(plan_day(DAYS[0], _session("call"), calendar))


def _page(kind, data, token=None):
    return {kind: data, "next_page_token": token}


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.sleeps = []

    def _sleep(self, s):
        self.sleeps.append(s)

    def test_pagination_merges_per_symbol(self):
        symbols = ["SPY261124C00100000", "SPY261124P00100000"]
        bar = {"t": "2026-11-23T14:50:00Z", "o": 1.0, "h": 1.1, "l": 0.9,
               "c": 1.05, "v": 10}
        calls = []

        def transport(url):
            calls.append(urllib.parse.parse_qs(urllib.parse.urlparse(url).query))
            if len(calls) == 1:
                return _page("bars", {symbols[0]: [bar]}, token="tok")
            return _page("bars", {symbols[0]: [dict(bar, t="2026-11-23T14:51:00Z")],
                                  symbols[1]: [bar]})

        merged = fetch_option_series("k", "s", "bars", symbols,
                                     start="a", end="b", transport=transport,
                                     sleep=self._sleep)
        self.assertEqual(len(merged[symbols[0]]), 2)
        self.assertEqual(len(merged[symbols[1]]), 1)
        self.assertNotIn("page_token", calls[0])
        self.assertEqual(calls[1]["page_token"], ["tok"])
        self.assertEqual(calls[0]["timeframe"], ["1Min"])
        self.assertEqual(self.sleeps, [0.25])  # inter-page pause only

    def test_unexpected_symbol_is_rejected(self):
        def transport(url):
            return _page("trades", {"SPY261124C00999000": []})
        with self.assertRaises(ValueError):
            fetch_option_series("k", "s", "trades", ["SPY261124C00100000"],
                                start="a", end="b", transport=transport,
                                sleep=self._sleep)

    def test_retryable_error_honors_retry_after(self):
        attempts = []

        def transport(url):
            attempts.append(url)
            if len(attempts) == 1:
                raise urllib.error.HTTPError(url, 429, "slow down",
                                             {"Retry-After": "7"}, io.BytesIO())
            return _page("bars", {"SPY261124C00100000": []})

        fetch_option_series("k", "s", "bars", ["SPY261124C00100000"],
                            start="a", end="b", transport=transport,
                            sleep=self._sleep)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.sleeps, [7])

    def test_forbidden_raises_immediately(self):
        def transport(url):
            raise urllib.error.HTTPError(url, 403, "forbidden", {},
                                         io.BytesIO())
        with self.assertRaises(urllib.error.HTTPError):
            fetch_option_series("k", "s", "bars", ["SPY261124C00100000"],
                                start="a", end="b", transport=transport,
                                sleep=self._sleep)
        self.assertEqual(self.sleeps, [])

    def test_missing_credentials_rejected(self):
        with self.assertRaises(ValueError):
            fetch_option_series("", "", "bars", ["SPY261124C00100000"],
                                start="a", end="b", transport=lambda u: {})

    def test_runaway_pagination_is_capped(self):
        def transport(url):
            return _page("bars", {"SPY261124C00100000": []}, token="again")
        with self.assertRaises(RuntimeError):
            fetch_option_series("k", "s", "bars", ["SPY261124C00100000"],
                                start="a", end="b", transport=transport,
                                sleep=self._sleep)


class AcquireTests(unittest.TestCase):
    def _transport(self, log):
        bar = {"t": "2026-11-23T14:50:00Z", "o": 1.0, "h": 1.1, "l": 0.9,
               "c": 1.05, "v": 10, "n": 2, "vw": 1.02}
        trade = {"t": "2026-11-23T14:50:01Z", "p": 1.05, "s": 1, "x": "C",
                 "c": ["I"]}

        def transport(url):
            log.append(url)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            first = q["symbols"][0].split(",")[0]
            kind = "bars" if "/options/bars" in url else "trades"
            return _page(kind, {first: [bar if kind == "bars" else trade]})
        return transport

    def test_end_to_end_then_resume_makes_no_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _write_csv(tmp / "spy.csv", {DAYS[0]: _session("call"),
                                         DAYS[1]: _session(),
                                         DAYS[2]: _session()})
            out = tmp / "out"
            calls = []
            summary = acquire(tmp / "spy.csv", out, "k", "s",
                              transport=self._transport(calls),
                              sleep=lambda s: None, log=lambda *a, **k: None)
            self.assertEqual(summary, {"resumed_or_skipped": 0, "fetched": 1,
                                       "tasks": 3})
            self.assertEqual(len(calls), 2)  # one bars + one trades page
            state = json.loads((out / "state.json").read_text())
            self.assertEqual(state["tasks"][DAYS[1]]["status"], "no_signal")
            self.assertEqual(state["tasks"][DAYS[2]]["status"], "no_signal")
            task = state["tasks"][DAYS[0]]
            self.assertEqual(task["status"], "done")
            self.assertEqual(task["bars"], 1)
            self.assertEqual(task["trades"], 1)
            self.assertEqual(task["contracts_with_bars"], 1)
            day_dir = out / "options" / DAYS[0]
            for name, digest in task["files"].items():
                data = (day_dir / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            plan = json.loads((day_dir / "plan.json").read_text())
            self.assertEqual(len(plan["contracts"]), 12)
            with (day_dir / "bars.csv").open(newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["symbol"], plan["contracts"][0])
            self.assertEqual(rows[0]["c"], "1.05")

            def forbidden(url):
                raise AssertionError("resume must not refetch finished days")
            again = acquire(tmp / "spy.csv", out, "k", "s",
                            transport=forbidden, sleep=lambda s: None,
                            log=lambda *a, **k: None)
            self.assertEqual(again, {"resumed_or_skipped": 3, "fetched": 0,
                                     "tasks": 3})

    def test_calendar_edge_day_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _write_csv(tmp / "spy.csv", {DAYS[0]: _session(),
                                         DAYS[1]: _session("put"),
                                         DAYS[2]: _session()})
            out = tmp / "out"
            acquire(tmp / "spy.csv", out, "k", "s",
                    transport=self._transport([]), sleep=lambda s: None,
                    log=lambda *a, **k: None)
            state = json.loads((out / "state.json").read_text())
            self.assertEqual(state["tasks"][DAYS[1]]["status"],
                             "calendar_edge")

    def test_invalid_option_bar_raises(self):
        def transport(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            first = q["symbols"][0].split(",")[0]
            return _page("bars", {first: [{"t": "2026-11-23T14:50:00Z",
                                           "o": 1.0, "h": 0.5, "l": 0.9,
                                           "c": 1.05, "v": 10}]})
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _write_csv(tmp / "spy.csv", {DAYS[0]: _session("call"),
                                         DAYS[1]: _session(),
                                         DAYS[2]: _session()})
            with self.assertRaises(ValueError):
                acquire(tmp / "spy.csv", tmp / "out", "k", "s",
                        transport=transport, sleep=lambda s: None,
                        log=lambda *a, **k: None)


if __name__ == "__main__":
    unittest.main()
