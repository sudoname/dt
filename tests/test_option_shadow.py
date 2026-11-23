import unittest
from datetime import timedelta

from option_shadow import contiguous, score, summarize
import tests.test_option_capture as fixtures
from tests.test_paper_service import UpForecast


class ShadowTests(unittest.TestCase):
    setUp = fixtures.CaptureTests.setUp
    tearDown = fixtures.CaptureTests.tearDown
    def test_two_good_boundary_quotes_do_not_hide_hour_long_gap(self):
        from datetime import datetime, timezone
        start = datetime(2026, 11, 23, 15, tzinfo=timezone.utc)
        ticks = [{"observed_at": (start + timedelta(seconds=n)).isoformat(),
                  "payload": {"quality": "fresh"}} for n in (0, 3595)]
        self.assertFalse(contiguous(ticks, start, start + timedelta(hours=1), 35))
        full = [{"observed_at": (start + timedelta(seconds=n)).isoformat(),
                 "payload": {"quality": "fresh"}} for n in range(0, 3600, 15)]
        self.assertTrue(contiguous(full, start, start + timedelta(hours=1), 35))
    def test_point_scenario_requires_positive_net_and_valid_greeks(self):
        contract = {"symbol": "SPY261125C00101000", "strike_price": 101.0,
                    "expiration_date": "2026-11-25", "type": "call"}
        snapshot = {"latestQuote": {"bp": 1.12, "ap": 1.20},
                    "greeks": {"delta": .5, "gamma": .02, "theta": -.08},
                    "impliedVolatility": .25}
        forecast = {"predicted_spy_price": 102.0}
        positive = score(contract, snapshot, forecast, 101.0)
        self.assertEqual(positive["status"], "point_scenario_positive")
        self.assertGreater(positive["model_net_dollars"], 0)
        self.assertEqual(score(contract, {**snapshot, "greeks": None},
                               forecast, 101.0)["status"],
                         "unresolved_missing_quote_or_greeks")
        self.assertEqual(score(contract, snapshot,
                               {"predicted_spy_price": 101.10}, 101.0)["status"],
                         "point_scenario_nonpositive")

    def test_shadow_report_keeps_marks_separate_from_fills(self):
        self.capture.neural = UpForecast()
        self.capture.step()
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        created = self.ledger.db.execute("SELECT created_at FROM option_capture_plans").fetchone()[0]
        self.feed.now += timedelta(seconds=15)
        self.feed.omit = plan["contracts"][0]["symbol"]
        self.capture.step()
        report = summarize(list(self.ledger.rows()), [
            ("SPY:2026-11-23:orb", plan, created, None)])
        self.assertEqual(report["capture_sessions"], 1)
        session = report["sessions"][0]
        self.assertEqual(session["model_direction"], "call")
        self.assertTrue(session["shadow_selected"])
        self.assertEqual(session["capture_state"], "incomplete")
        self.assertTrue(all(x["state"] == "unresolved" for x in
                            session["contract_coverage"]))
        self.assertNotIn("pnl_after_fees", session)

    def test_completed_horizon_keeps_gross_marks_out_of_promotion(self):
        self.capture.neural = UpForecast()
        self.capture.step()
        plan, _ = self.capture.get_plan("SPY:2026-11-23:orb")
        created = self.ledger.db.execute("SELECT created_at FROM option_capture_plans").fetchone()[0]
        from datetime import datetime
        deadline = datetime.fromisoformat(plan["deadline"])
        while self.feed.now + timedelta(seconds=15) < deadline:
            self.feed.now += timedelta(seconds=15)
            self.capture.step()
        self.feed.now = deadline - timedelta(seconds=5)
        self.capture.step()
        self.feed.now = datetime.fromisoformat(plan["exit_capture_until"]) - timedelta(seconds=5)
        self.capture.step()
        self.feed.now += timedelta(seconds=10)
        self.capture.step()
        _, finished = self.capture.get_plan("SPY:2026-11-23:orb")
        session = summarize(list(self.ledger.rows()), [
            ("SPY:2026-11-23:orb", plan, created, finished)])["sessions"][0]
        self.assertEqual(session["capture_state"], "complete")
        self.assertEqual({c["state"] for c in session["contract_coverage"]},
                         {"mark_derived_fee_unknown"})
        self.assertFalse(any(c["exit_path_complete"] for c in session["contract_coverage"]))
        self.assertEqual(session["quote_path_replay"]["orb_atm"]["state"], "unresolved")
        self.assertIsNotNone(session["gross_mark_comparison_fee_unknown"]["shadow_minus_atm"])
        self.assertNotIn("pnl_after_fees", session)


if __name__ == "__main__":
    unittest.main()
