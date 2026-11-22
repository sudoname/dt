"""Hand-check timing and adverse execution assumptions of the lab replay."""
import unittest
from spy_orb import exit_trade, signal, price_pnl


def bars():
    return [(100.0, 100.2, 99.8, 100.0)] * 390


class ReplayTests(unittest.TestCase):
    def test_requires_completed_post_range_five_minute_bar(self):
        x = bars()
        x[18] = (100, 110, 99, 109)  # within an unfinished 09:45 bar
        self.assertIsNone(signal(x))
        x[19] = (100, 101, 99, 100.5)
        x[20] = (101, 101.2, 100.8, 101)
        p = signal(x)
        self.assertEqual(p["entry_index"], 20)
        self.assertEqual(p["entry"], 101)

    def test_stop_wins_intraminute_ambiguity(self):
        x = bars()
        p = {"entry_index": 20, "entry": 101, "stop": 99, "target": 103}
        x[20] = (101, 104, 98, 102)
        self.assertEqual(exit_trade(x, p)["outcome"], "stop")

    def test_gap_through_stop_gets_worse_fill(self):
        x = bars()
        p = {"entry_index": 20, "entry": 101, "stop": 99, "target": 103}
        x[20] = (97, 98, 96, 97)
        self.assertEqual(exit_trade(x, p)["exit"], 97)

    def test_costs_apply_once_to_each_side(self):
        p = {"entry": 100}
        exit_result = {"exit": 101}
        self.assertEqual(price_pnl(p, exit_result, 2, 0, 0), 2)
        self.assertAlmostEqual(price_pnl(p, exit_result, 2, 10, 1), 2 *
                               (101 * .999 - 100 * 1.001) - 2)


if __name__ == "__main__":
    unittest.main()
