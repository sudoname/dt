"""Tests for the SPY session-calendar extension writer. No network."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from extend_spy_minutes import FROZEN, rth_rows, write_extension
from nn_forecast import ET, _read_sessions


def _bars(day, minutes):
    open_et = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
    out = []
    for m in minutes:
        t = (open_et + timedelta(minutes=m)).astimezone(timezone.utc)
        out.append({"t": t.isoformat().replace("+00:00", "Z"),
                    "o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0, "v": 10})
    return out


class ExtendTests(unittest.TestCase):
    def test_rth_filter_keeps_exactly_the_regular_session(self):
        day = datetime(2026, 3, 16).date()
        # -1 = 09:29 premarket, 390 = 16:00 close auction minute: both out.
        bars = _bars(day, range(-1, 391))
        rows = rth_rows(bars)
        self.assertEqual(len(rows), 390)
        self.assertTrue(rows[0]["iminu"].endswith("1330" + "00"))  # EDT open

    def test_written_extension_parses_as_complete_session(self):
        day = datetime(2026, 3, 16).date()
        rows = rth_rows(_bars(day, range(390)))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_extension(rows, Path(tmp) / "ext.csv")
            sessions = _read_sessions(path)
        self.assertEqual(list(sessions), ["2026-03-16"])
        self.assertEqual(len(sessions["2026-03-16"]), 390)

    def test_incomplete_session_is_dropped_by_reader(self):
        day = datetime(2026, 3, 16).date()
        rows = rth_rows(_bars(day, range(389)))  # one minute missing
        with tempfile.TemporaryDirectory() as tmp:
            path = write_extension(rows, Path(tmp) / "ext.csv")
            self.assertEqual(_read_sessions(path), {})

    def test_refuses_to_overwrite_frozen_dataset(self):
        with self.assertRaises(ValueError):
            write_extension([], FROZEN)


if __name__ == "__main__":
    unittest.main()
