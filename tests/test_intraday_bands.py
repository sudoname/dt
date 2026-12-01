import csv
import tempfile
import unittest
from pathlib import Path

from intraday_bands import (
    ARMS, CHECKS, daily_totals, net, previous_closes, replay_day, session_vwap, simulate, thresholds,
)


def bar(price, volume=1):
    return (price, price, price, price, volume)


class BandStudyTests(unittest.TestCase):
    def test_gap_adjusted_anchors_and_fixed_width(self):
        self.assertEqual(thresholds("fixed_atr", 100, 110, 10, .01), (96, 104))
        lower, upper = thresholds("time_of_day", 100, 110, 10, .01)
        self.assertAlmostEqual(lower, 99)
        self.assertAlmostEqual(upper, 111.1)

    def test_completed_minute_check_next_open_stop_and_reentry(self):
        bars = [bar(100) for _ in range(390)]
        bars[17] = bar(120)  # between checks
        bars[29] = bar(103)
        bars[30] = (104, 104, 97, 97, 1)
        bars[31] = bar(96)
        bars[59] = bar(97)
        bars[60] = bar(96)
        bars[61] = bar(103)
        bars[62] = bar(104)
        bounds = {i: (98, 102) for i in CHECKS}
        trades = replay_day("2026-01-05", "fixed_atr", bars, session_vwap(bars), bounds)
        self.assertEqual([(t["side"], t["entry_et"], t["exit_et"], t["entry"], t["exit"])
                          for t in trades],
                         [("long", "10:00", "10:01", 104, 96),
                          ("short", "10:30", "10:32", 96, 104)])
        day = trades[0]["date"]
        summed = daily_totals([day, "2026-01-06"], trades, 5)
        self.assertAlmostEqual(summed[day], sum(net(t, 5) for t in trades))
        self.assertEqual(summed["2026-01-06"], 0)
        self.assertAlmostEqual(net(trades[1], 5), (96-104)*5000/96 - .0005*200*5000/96 - 2)

    def test_threshold_equality_and_scheduled_flat(self):
        bars = [bar(100)] * 390
        bars[29] = bar(102)
        for i in range(59, 390):
            bars[i] = bar(104)
        bars[385] = bar(105)
        trades = replay_day("x", "time_of_day", bars, session_vwap(bars),
                            {i: (98, 102) for i in CHECKS})
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["entry_et"], trades[0]["exit_et"], trades[0]["exit"],
                          trades[0]["reason"]), ("10:30", "15:55", 105, "time"))

    def test_warmup_and_current_session_does_not_change_its_own_bands(self):
        days = {f"2025-04-{i:02d}": [bar(100)] * 390 for i in range(1, 16)}
        day = "2025-04-15"
        days[day][29] = bar(110)
        prior = {d: 100 for d in days}
        eligible, trades = simulate(days, prior)
        self.assertEqual(eligible, [day])
        self.assertEqual([(t["arm"], t["entry_et"]) for t in trades],
                         [(arm, "10:00") for arm in ARMS])

    def test_wilder_update_uses_prior_full_days_only(self):
        days = {f"2025-04-{i:02d}": [bar(100)] * 390 for i in range(1, 17)}
        # Initial true ranges = 10, then range = 24. Next ATR = 11.
        for d, bars in days.items():
            bars[0] = (100, 105, 95, 100, 1)
        days["2025-04-15"][0] = (100, 112, 88, 100, 1)
        bars = days["2025-04-16"]
        bars[29] = bar(104.3)
        bars[59] = bar(104.5)
        _, trades = simulate(days, {d: 100 for d in days})
        fixed = [t["entry_et"] for t in trades if t["arm"] == "fixed_atr" and t["date"] == "2025-04-16"]
        self.assertEqual(fixed, ["10:30"])

    def test_intraday_width_uses_historical_same_clock_and_includes_zero_moves(self):
        days = {f"2025-04-{i:02d}": [bar(100)] * 390 for i in range(1, 16)}
        for i, (d, bars) in enumerate(days.items()):
            if i < 7:
                bars[29] = bar(102)
            if i < 14:
                bars[59] = bar(105)
        today = days["2025-04-15"]
        today[29] = bar(100.9)  # below 1% at the first check
        today[59] = bar(104)  # below 5% at the second
        today[89] = bar(101)  # previous 14 day moves all zero at the third
        _, trades = simulate(days, {d: 100 for d in days})
        self.assertEqual([t["entry_et"] for t in trades if t["arm"] == "time_of_day"], ["11:00"])

    def test_vwap_weights_and_zero_volume(self):
        self.assertEqual(session_vwap([bar(999, 0), bar(100, 3), (109, 112, 106, 109, 1)]),
                         [None, 100, 102.25])

    def test_early_close_and_duplicate_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "closes.csv"
            with path.open("w", newline="") as file:
                writer = csv.writer(file)
                writer.writerows([["iminu", "pcls"], ["20240703165900", 99],
                                  ["20240705195900", 101], ["20240705195900", 102],
                                  ["20240708195900", 104]])
            self.assertEqual(previous_closes(path), {"2024-07-05": 99, "2024-07-08": None})
