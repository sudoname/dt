from datetime import date, timedelta
import unittest

from verify_spy_bars import compare, sample_dates


class SourceCheckTests(unittest.TestCase):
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
