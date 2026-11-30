from datetime import date, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from verify_spy_bars import compare, reference_windows, sample_dates


class SourceCheckTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("duckdb"), "optional verification dependency")
    def test_sip_csv_utc_boundaries_and_duplicate_minutes(self):
        day = "2025-03-10"
        lines = ["iminu,popn,phgh,plow,pcls"]
        for start in ("13:30", "19:30"):
            for i in range(30):
                stamp = datetime.fromisoformat(day + "T" + start) + timedelta(minutes=i)
                lines.append(stamp.strftime("%Y%m%d%H%M%S") + f",{100+i},{102+i},99,{101+i}")
        lines.append(lines[-1])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "SPY_1min.csv"
            path.write_text("\n".join(lines) + "\n")
            windows = reference_windows([day], sip_csv=path)
        self.assertEqual(windows[day, "opening"]["ohlc"], [100, 131, 99, 130])
        self.assertEqual(windows[day, "closing"]["unique_minutes"], 30)
        self.assertIsNone(windows[day, "closing"]["ohlc"])

    def test_fixed_sample_spans_three_years(self):
        days = [(date(y, 3, 1) + timedelta(days=i)).isoformat()
                for y in (2024, 2025, 2026) for i in range(40)]
        sample = sample_dates(days)
        self.assertEqual(24, len(set(sample)))
        self.assertEqual(sample, sample_dates(days[::-1]))

    def test_boundary_windows_and_incomplete_reference(self):
        day = "2025-03-10"
        bars = [(10, 12, 9, 11)] * 30 + [(1, 999, .01, 1)] * 330 + [(20, 22, 19, 21)] * 30
        reference = {(day, "opening"): {"rows": 30, "unique_minutes": 30, "ohlc": [10, 11, 9, 10]},
                     (day, "closing"): {"rows": 29, "unique_minutes": 29, "ohlc": None}}
        result = compare({day: bars}, [day], reference)
        self.assertEqual(result["sessions"][day]["opening"]["difference_usd_primary_minus_reference"],
                         {"open": 0, "high": 1, "low": 0, "close": 1})
        self.assertIsNone(result["sessions"][day]["closing"]["difference_usd_primary_minus_reference"])
        self.assertEqual(result["fully_compared_sessions"], 0)
