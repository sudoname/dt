"""Offline tests for the slow VRP replay logic (no databento, no evidence)."""
from __future__ import annotations

import unittest
from datetime import date

from slow_vrp_replay import (bootstrap, replay, resolve_cycle, score,
                             valid_leg)


def q(bid, ask, bid_sz=10, ask_sz=10):
    return dict(bid=bid, ask=ask, bid_sz=bid_sz, ask_sz=ask_sz)


ENTRY = date(2024, 1, 2)
EXPIRY = date(2024, 2, 16)  # 45 days out


def run(credit, day_marks, settle=None, last_mark=date(2026, 12, 24)):
    return resolve_cycle(credit, ENTRY, EXPIRY, 460.0, 455.0, day_marks,
                         settle, last_mark)


class TestLegValidity(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(valid_leg(q(1.0, 1.1), "ask"))

    def test_rejects_missing_zero_bid_crossed_and_empty_side(self):
        self.assertFalse(valid_leg(None, "ask"))
        self.assertFalse(valid_leg(q(0.0, 1.1), "ask"))
        self.assertFalse(valid_leg(q(1.2, 1.1), "ask"))
        self.assertFalse(valid_leg(q(1.0, 1.1, ask_sz=0), "ask"))
        # zero size on the un-needed side is fine
        self.assertTrue(valid_leg(q(1.0, 1.1, bid_sz=0), "ask"))


class TestExits(unittest.TestCase):
    def test_profit_exit_at_half_credit(self):
        # credit 0.80, d = 1.30 - 0.90 = 0.40 <= 0.40
        marks = [(date(2024, 1, 10), q(1.25, 1.30), q(0.90, 0.95))]
        r = run(0.80, marks)
        self.assertEqual(r["exit_reason"], "profit")
        self.assertEqual(r["debit"], 0.40)
        self.assertEqual(r["fees"], 4.0)
        self.assertEqual(r["net"], (0.80 - 0.40) * 100 - 4.0)
        self.assertEqual(r["hold_days"], 8)

    def test_loss_exit_at_twice_credit(self):
        # d = 2.00 - 0.40 = 1.60 >= 1.60
        marks = [(date(2024, 1, 10), q(1.95, 2.00), q(0.40, 0.45))]
        r = run(0.80, marks)
        self.assertEqual(r["exit_reason"], "loss")
        self.assertEqual(r["net"], (0.80 - 1.60) * 100 - 4.0)

    def test_profit_checked_before_loss_before_time(self):
        # Degenerate credit where d satisfies profit first.
        marks = [(date(2024, 1, 30), q(0.10, 0.10), q(0.10, 0.10))]
        r = run(0.80, marks)  # d = 0, DTE 17 (also time-eligible)
        self.assertEqual(r["exit_reason"], "profit")

    def test_time_exit_at_dte_21(self):
        d21 = EXPIRY - timedelta_days(21)
        marks = [(d21 - timedelta_days(1), q(1.0, 1.05), q(0.40, 0.45)),
                 (d21, q(1.0, 1.05), q(0.40, 0.45))]
        r = run(0.80, marks)  # d = 0.65: no profit/loss trigger
        self.assertEqual(r["exit_reason"], "time")
        self.assertEqual(r["exit_date"], d21)

    def test_no_time_exit_before_dte_21(self):
        marks = [(date(2024, 1, 10), q(1.0, 1.05), q(0.40, 0.45))]
        r = run(0.80, marks, settle=470.0)
        self.assertEqual(r["exit_reason"], "expiry")

    def test_missing_mark_day_skipped_never_reconstructed(self):
        marks = [(date(2024, 1, 10), q(0.30, 0.35), None),       # missing long
                 (date(2024, 1, 11), q(0.30, 0.35, ask_sz=0),    # empty ask
                  q(0.10, 0.12)),
                 (date(2024, 1, 12), q(0.30, 0.35), q(0.10, 0.12))]
        r = run(0.80, marks)
        self.assertEqual(r["missing_marks"], 2)
        self.assertEqual(r["exit_date"], date(2024, 1, 12))

    def test_marks_outside_hold_ignored(self):
        marks = [(ENTRY, q(0.1, 0.1), q(0.1, 0.1)),              # entry day
                 (EXPIRY + timedelta_days(1), q(0.1, 0.1), q(0.1, 0.1))]
        r = run(0.80, marks, settle=470.0)
        self.assertEqual(r["exit_reason"], "expiry")
        self.assertEqual(r["missing_marks"], 0)


class TestSettlement(unittest.TestCase):
    def test_otm_expiry_keeps_full_credit_minus_entry_fees(self):
        r = run(0.80, [], settle=470.0)
        self.assertEqual(r["debit"], 0.0)
        self.assertEqual(r["fees"], 2.0)
        self.assertEqual(r["net"], 0.80 * 100 - 2.0)

    def test_between_strikes_partial_intrinsic(self):
        r = run(0.80, [], settle=457.5)  # max(460-457.5,0)-max(455-457.5,0)
        self.assertEqual(r["debit"], 2.5)
        self.assertEqual(r["net"], (0.80 - 2.5) * 100 - 2.0)

    def test_deep_itm_capped_at_width(self):
        r = run(0.80, [], settle=400.0)
        self.assertEqual(r["debit"], 5.0)

    def test_unresolved_when_expiry_beyond_marks(self):
        r = run(0.80, [], settle=None, last_mark=date(2024, 2, 1))
        self.assertEqual(r["status"], "unresolved")


class TestReplay(unittest.TestCase):
    def _cycles(self):
        return [
            (date(2024, 1, 2), date(2024, 2, 16), 0.80, 460.0, 455.0, {}),
            (date(2024, 2, 1), date(2024, 3, 15), 0.90, 470.0, 465.0, {}),
        ]

    def test_overlap_skip_when_prior_cycle_still_open(self):
        # First cycle exits on 2024-02-05 (time would be later; force loss).
        marks = {
            date(2024, 1, 2): [(date(2024, 2, 5), q(2.0, 2.1), q(0.4, 0.5))],
            date(2024, 2, 1): [(date(2024, 2, 20), q(0.1, 0.2), q(0.05, 0.1))],
        }
        spy = {date(2024, 1, 2): 470.0, date(2024, 2, 16): 470.0,
               date(2024, 3, 15): 470.0}
        recs = replay(self._cycles(), marks, spy, date(2026, 12, 24))
        self.assertEqual(recs[0]["status"], "completed")
        self.assertEqual(recs[0]["exit_date"], "2024-02-05")
        self.assertEqual(recs[1]["status"], "skipped_overlap")

    def test_no_skip_when_prior_exited_before_entry(self):
        marks = {
            date(2024, 1, 2): [(date(2024, 1, 31), q(0.2, 0.25), q(0.05, 0.1))],
            date(2024, 2, 1): [(date(2024, 2, 23), q(0.2, 0.25), q(0.05, 0.1))],
        }
        spy = dict.fromkeys([date(2024, 1, 2), date(2024, 2, 1)], 470.0)
        recs = replay(self._cycles(), marks, spy, date(2026, 12, 24))
        self.assertEqual([r["status"] for r in recs], ["completed", "completed"])

    def test_nonpositive_credit_skipped(self):
        cycles = [(date(2024, 1, 2), date(2024, 2, 16), -0.05, 460.0, 455.0, {})]
        recs = replay(cycles, {date(2024, 1, 2): []}, {}, date(2026, 12, 24))
        self.assertEqual(recs[0]["status"], "skipped_credit")

    def test_reserve_and_breach_flag(self):
        # max loss (credit-5)*100 - 4 never exceeds reserve (5-credit)*100+4
        marks = {date(2024, 1, 2): [(date(2024, 1, 10),
                                     q(5.0, 5.2), q(0.1, 0.2))]}
        spy = {date(2024, 1, 2): 470.0}
        recs = replay([self._cycles()[0]], marks, spy, date(2026, 12, 24))
        r = recs[0]
        self.assertEqual(r["reserve"], (5 - 0.80) * 100 + 4)
        # d = 5.1, net = (0.8-5.1)*100-4 = -434 > -(424)? breach expected
        self.assertEqual(r["net"], -434.0)
        self.assertTrue(r["reserve_breach"])

    def test_crash_label_requires_10pct_drop_in_hold(self):
        marks = {date(2024, 1, 2): [(date(2024, 1, 10),
                                     q(0.2, 0.25), q(0.05, 0.1))]}
        spy = {date(2024, 1, 2): 470.0, date(2024, 1, 8): 420.0,
               date(2024, 1, 15): 470.0}  # after exit: must not count
        recs = replay([self._cycles()[0]], marks, spy, date(2026, 12, 24))
        self.assertTrue(recs[0]["crash_in_hold"])
        spy2 = {date(2024, 1, 2): 470.0, date(2024, 1, 8): 430.0}
        recs2 = replay([self._cycles()[0]], marks, spy2, date(2026, 12, 24))
        self.assertFalse(recs2[0]["crash_in_hold"])


class TestScore(unittest.TestCase):
    def _done(self, nets, reserve=424.0, breach=False):
        return [dict(status="completed", net=n, reserve=reserve,
                     reserve_breach=breach, crash_in_hold=False)
                for n in nets]

    def test_underpowered_below_24(self):
        agg = score(self._done([10.0] * 23))
        self.assertEqual(agg["verdict"], "UNDERPOWERED")

    def test_indicative_positive(self):
        nets = [60.0] * 20 + [-40.0] * 4
        agg = score(self._done(nets))
        self.assertEqual(agg["verdict"], "INDICATIVE_POSITIVE")
        self.assertEqual(agg["total_net"], 1040.0)
        self.assertAlmostEqual(agg["profit_factor"], 1200 / 160, places=3)

    def test_not_supported_on_profit_factor(self):
        nets = [60.0] * 12 + [-55.0] * 12  # net > 0 but PF ~1.09
        agg = score(self._done(nets))
        self.assertEqual(agg["verdict"], "NOT_SUPPORTED")

    def test_not_supported_on_reserve_breach(self):
        agg = score(self._done([60.0] * 24, breach=True))
        self.assertEqual(agg["verdict"], "NOT_SUPPORTED")

    def test_not_supported_on_drawdown(self):
        # single -1300 dip vs mean reserve 424 -> dd > 3 * reserve
        nets = [60.0] * 12 + [-650.0, -650.0] + [200.0] * 10
        agg = score(self._done(nets))
        self.assertGreater(agg["max_drawdown"], 3 * 424)
        self.assertEqual(agg["verdict"], "NOT_SUPPORTED")

    def test_unresolved_excluded_from_stats(self):
        recs = self._done([60.0] * 24) + [dict(status="unresolved")]
        agg = score(recs)
        self.assertEqual(agg["completed"], 24)
        self.assertEqual(agg["unresolved"], 1)
        self.assertEqual(agg["total_net"], 1440.0)


class TestBootstrap(unittest.TestCase):
    def test_deterministic_with_frozen_seed(self):
        nets = [60.0, -40.0, 55.0, 10.0, -20.0, 70.0] * 5
        a = bootstrap(nets)
        b = bootstrap(nets)
        self.assertEqual(a, b)
        self.assertEqual(a["seed"], 1545)
        self.assertEqual(a["family_m"], 32)
        self.assertEqual(a["mean"], round(sum(nets) / len(nets), 2))
        self.assertLessEqual(a["ci95"][0], a["mean"])
        self.assertLessEqual(a["mean"], a["ci95"][1])

    def test_add_one_floor(self):
        # Strongly positive sample: p bounded below by 1/(draws+1)
        a = bootstrap([100.0] * 30)
        self.assertAlmostEqual(a["p_one_sided"], 1 / 20001, places=5)


def timedelta_days(n):
    from datetime import timedelta
    return timedelta(days=n)


if __name__ == "__main__":
    unittest.main()
