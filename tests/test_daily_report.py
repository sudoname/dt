import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from daily_report import (build_digest, format_telegram, recommendations,
                          sanitize_digest, send_telegram, split_message,
                          write_outputs)


HEALTHY = {"healthy": True, "age_seconds": 60.0, "last_state": "position_flat",
           "last_heartbeat": "2026-11-25T21:59:00+00:00"}
STALE = {"healthy": False, "age_seconds": 90000.0, "last_state": "error:SafetyHalt",
         "last_heartbeat": "2026-11-24T15:00:00+00:00"}


def strategies_report(decisions, strategies):
    return {"schema": "dt-paper-strategy-report-v1",
            "decisions": decisions, "strategies": strategies}


def paired_report(**overrides):
    report = {"paired_complete_sessions": 12, "candidate_sessions": 14,
              "entry_fills": 20,
              "sessions": [{"date": "2026-11-24", "capture_complete": True},
                           {"date": "2026-11-25", "capture_complete": True}],
              "protocol": {"start_date": "2026-11-23", "review_date": "2027-02-26"},
              "requirements": {"complete_sessions": 60, "exact_entry_fills": 100},
              "totals_after_order_fees": {"baseline": -12.30, "neural": 4.10,
                                          "paired_neural_minus_baseline": -16.40},
              "promotion": "blocked"}
    report.update(overrides)
    return report


class DigestTests(unittest.TestCase):
    def test_digest_filters_today_and_computes_gate(self):
        decisions = [
            {"candidate_id": "SPY:2026-11-25:orb", "strategy": "baseline",
             "action": "trade", "direction": "call",
             "state": "fill_backed_after_order_fees", "reason": None,
             "pnl_after_fees": -3.42},
            {"candidate_id": "SPY:2026-11-24:orb", "strategy": "baseline",
             "action": "trade", "direction": "put", "state": "unresolved",
             "reason": "entry open", "pnl_after_fees": None},
        ]
        digest = build_digest("2026-11-25",
                              strategies_report(decisions, {"baseline": {
                                  "decisions": 2, "trades": 2, "abstentions": 0,
                                  "missed_fills": 0, "exact_after_fee_outcomes": 1,
                                  "unresolved": 1, "resolved_after_fee_pnl": -3.42,
                                  "complete_after_fee_pnl": None}}),
                              paired_report(), HEALTHY, HEALTHY,
                              now=datetime(2026, 11, 25, 22, 10, tzinfo=timezone.utc))
        self.assertTrue(digest["today"]["had_signal"])
        self.assertEqual(len(digest["today"]["decisions"]), 1)
        self.assertEqual(digest["today"]["decisions"][0]["candidate_id"],
                         "SPY:2026-11-25:orb")
        self.assertEqual(digest["gate"]["paired_complete_sessions"], 12)
        self.assertEqual(digest["gate"]["required_sessions"], 60)
        self.assertEqual(digest["gate"]["days_until_review"], 93)
        # Weekdays Nov 26..Feb 26 inclusive: 67 (holiday-blind).
        self.assertEqual(digest["gate"]["trading_days_until_review"], 67)
        # Weekdays Nov 23..Nov 25 inclusive.
        self.assertEqual(digest["gate"]["trading_days_elapsed"], 3)
        self.assertEqual(digest["unresolved_candidates"], ["SPY:2026-11-24:orb"])

    def test_digest_tolerates_missing_reports(self):
        digest = build_digest("2026-11-25", None, None, STALE, HEALTHY)
        self.assertIsNone(digest["cumulative"])
        self.assertIsNone(digest["gate"])
        ids = [rec["id"] for rec in recommendations(digest)]
        self.assertIn("reports_missing", ids)
        self.assertIn("service_stopped_early", ids)


class RecommendationTests(unittest.TestCase):
    def base_digest(self, *, strategies=None, decisions=(), paired=None,
                    paper=HEALTHY, capture=HEALTHY):
        strategies = strategies if strategies is not None else {
            "baseline": {"decisions": 12, "trades": 9, "abstentions": 3,
                         "missed_fills": 0, "exact_after_fee_outcomes": 9,
                         "unresolved": 0, "resolved_after_fee_pnl": 10.0,
                         "complete_after_fee_pnl": 10.0},
            "neural": {"decisions": 12, "trades": 8, "abstentions": 4,
                       "missed_fills": 0, "exact_after_fee_outcomes": 8,
                       "unresolved": 0, "resolved_after_fee_pnl": 5.0,
                       "complete_after_fee_pnl": 5.0}}
        digest = build_digest("2026-11-25",
                              strategies_report(list(decisions), strategies),
                              paired or paired_report(), paper, capture,
                              now=datetime(2026, 11, 25, 22, 10, tzinfo=timezone.utc))
        return digest

    def ids(self, digest):
        return [rec["id"] for rec in recommendations(digest)]

    def test_quiet_day_yields_only_no_signal(self):
        ids = self.ids(self.base_digest())
        self.assertEqual(ids, ["no_signal_day"])

    def test_unresolved_outcomes_warns_with_public_text_sanitized(self):
        strategies = {"baseline": {"decisions": 2, "trades": 2, "abstentions": 0,
                                   "missed_fills": 0, "exact_after_fee_outcomes": 1,
                                   "unresolved": 1, "resolved_after_fee_pnl": 1.0,
                                   "complete_after_fee_pnl": None}}
        decisions = [{"candidate_id": "SPY:2026-11-24:orb", "strategy": "baseline",
                      "action": "trade", "direction": "put", "state": "unresolved",
                      "reason": None, "pnl_after_fees": None}]
        digest = self.base_digest(strategies=strategies, decisions=decisions)
        recs = recommendations(digest)
        rec = next(r for r in recs if r["id"] == "unresolved_outcomes")
        self.assertIn("SPY:2026-11-24:orb", rec["text"])
        self.assertNotIn("SPY:", rec["public_text"])

    def test_missed_fill_rate_threshold(self):
        strategies = {"baseline": {"decisions": 10, "trades": 10, "abstentions": 0,
                                   "missed_fills": 3, "exact_after_fee_outcomes": 7,
                                   "unresolved": 0, "resolved_after_fee_pnl": 0.0,
                                   "complete_after_fee_pnl": 0.0}}
        digest = self.base_digest(strategies=strategies)
        self.assertIn("missed_fill_rate_high", self.ids(digest))
        strategies["baseline"]["missed_fills"] = 2  # 20% stays quiet
        digest = self.base_digest(strategies=strategies)
        self.assertNotIn("missed_fill_rate_high", self.ids(digest))

    def test_neural_trailing_threshold(self):
        digest = self.base_digest(paired=paired_report(
            totals_after_order_fees={"paired_neural_minus_baseline": -50.0}))
        self.assertIn("neural_trailing_baseline", self.ids(digest))
        digest = self.base_digest(paired=paired_report(
            totals_after_order_fees={"paired_neural_minus_baseline": -49.0}))
        self.assertNotIn("neural_trailing_baseline", self.ids(digest))
        digest = self.base_digest(paired=paired_report(
            paired_complete_sessions=9,
            totals_after_order_fees={"paired_neural_minus_baseline": -500.0}))
        self.assertNotIn("neural_trailing_baseline", self.ids(digest))

    def test_pace_behind_review_when_sessions_cannot_be_reached(self):
        digest = self.base_digest(paired=paired_report(
            protocol={"start_date": "2026-11-23", "review_date": "2026-12-05"}))
        self.assertIn("pace_behind_review", self.ids(digest))

    def test_capture_incomplete_sessions_flagged(self):
        digest = self.base_digest(paired=paired_report(
            sessions=[{"date": "2026-11-24", "capture_complete": False}]))
        self.assertIn("capture_incomplete_sessions", self.ids(digest))

    def test_today_missed_fill_and_abstention_divergence(self):
        strategies = {"baseline": {"decisions": 12, "trades": 12, "abstentions": 0,
                                   "missed_fills": 1, "exact_after_fee_outcomes": 11,
                                   "unresolved": 0, "resolved_after_fee_pnl": 0.0,
                                   "complete_after_fee_pnl": 0.0},
                      "neural": {"decisions": 12, "trades": 8, "abstentions": 4,
                                 "missed_fills": 0, "exact_after_fee_outcomes": 8,
                                 "unresolved": 0, "resolved_after_fee_pnl": 0.0,
                                 "complete_after_fee_pnl": 0.0}}
        decisions = [{"candidate_id": "SPY:2026-11-25:orb", "strategy": "baseline",
                      "action": "trade", "direction": "call", "state": "missed_fill",
                      "reason": None, "pnl_after_fees": 0.0}]
        ids = self.ids(self.base_digest(strategies=strategies, decisions=decisions))
        self.assertIn("today_missed_fill", ids)
        self.assertIn("abstention_divergence", ids)
        self.assertNotIn("no_signal_day", ids)

    def test_fee_unknown_blocker_only_for_past_dates(self):
        decisions = [{"candidate_id": "SPY:2026-11-24:orb", "strategy": "baseline",
                      "action": "trade", "direction": "call",
                      "state": "fill_backed_fee_unknown", "reason": None,
                      "pnl_after_fees": None}]
        digest = self.base_digest(decisions=decisions)
        self.assertIn("fee_unknown_blocker", self.ids(digest))
        decisions[0]["candidate_id"] = "SPY:2026-11-25:orb"
        digest = self.base_digest(decisions=decisions)
        self.assertNotIn("fee_unknown_blocker", self.ids(digest))

    def test_severity_ordering(self):
        digest = self.base_digest(paper=STALE, paired=paired_report(
            sessions=[{"date": "2026-11-24", "capture_complete": False}]))
        recs = recommendations(digest)
        severities = [rec["severity"] for rec in recs]
        self.assertEqual(severities, sorted(
            severities, key=lambda s: {"crit": 0, "warn": 1, "info": 2}[s]))
        self.assertEqual(recs[0]["id"], "service_stopped_early")


class SanitizeTests(unittest.TestCase):
    def digest_with_private_detail(self):
        decisions = [{"candidate_id": "SPY:2026-11-25:orb", "strategy": "baseline",
                      "action": "trade", "direction": "call",
                      "state": "fill_backed_after_order_fees", "reason": None,
                      "pnl_after_fees": -3.42}]
        strategies = {"baseline": {"decisions": 1, "trades": 1, "abstentions": 0,
                                   "missed_fills": 0, "exact_after_fee_outcomes": 1,
                                   "unresolved": 0, "resolved_after_fee_pnl": -3.42,
                                   "complete_after_fee_pnl": -3.42}}
        digest = build_digest("2026-11-25", strategies_report(decisions, strategies),
                              paired_report(paired_complete_sessions=11,
                                            totals_after_order_fees={
                                                "paired_neural_minus_baseline": -64.0}),
                              HEALTHY, HEALTHY,
                              now=datetime(2026, 11, 25, 22, 10, tzinfo=timezone.utc))
        digest["recommendations"] = recommendations(digest)
        return digest

    def test_public_dict_contains_no_private_fields(self):
        digest = self.digest_with_private_detail()
        self.assertTrue(any("$" in rec["text"]
                            for rec in digest["recommendations"]))
        public = sanitize_digest(digest)
        serialized = json.dumps(public)
        for marker in ("$", "pnl_after_fees", "candidate_id", "model_sha256",
                       "3.42", "SPY:", "totals_after_order_fees"):
            self.assertNotIn(marker, serialized)
        self.assertEqual(public["schema"], "dt-daily-public-v1")
        self.assertEqual(public["cumulative"][0]["pnl_state"], "complete")
        self.assertEqual(public["today"]["decisions"][0]["state"],
                         "fill_backed_after_order_fees")

    def test_sanitizer_fails_closed_on_dollar_leak(self):
        digest = self.digest_with_private_detail()
        digest["recommendations"].append({"id": "bad", "severity": "info",
                                          "text": "x", "public_text": "costs $9"})
        with self.assertRaises(ValueError):
            sanitize_digest(digest)


class TelegramTests(unittest.TestCase):
    def test_split_message_respects_limit_and_lines(self):
        text = "\n".join(f"line {i} " + "x" * 90 for i in range(100))
        chunks = split_message(text, limit=1000)
        self.assertTrue(all(len(chunk) <= 1000 for chunk in chunks))
        self.assertEqual("\n".join(chunks), text)
        for chunk in chunks:
            self.assertTrue(chunk.startswith("line"))

    def test_send_telegram_posts_json_chunks(self):
        calls = []

        class FakeResponse:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        def opener(request, timeout):
            calls.append((request.full_url, json.loads(request.data)))
            return FakeResponse()

        text = "\n".join("y" * 100 for _ in range(60))  # > 4000 chars
        sent = send_telegram("TOKEN", "CHAT", text, opener=opener)
        self.assertGreaterEqual(sent, 2)
        self.assertEqual(len(calls), sent)
        for url, payload in calls:
            self.assertIn("/botTOKEN/sendMessage", url)
            self.assertEqual(payload["chat_id"], "CHAT")
            self.assertTrue(payload["text"])

    def test_format_telegram_distinguishes_empty_report_from_missing(self):
        empty = build_digest("2026-11-25", strategies_report([], {}),
                             paired_report(), HEALTHY, HEALTHY,
                             now=datetime(2026, 11, 25, 22, 10, tzinfo=timezone.utc))
        self.assertIn("no strategy activity recorded yet", format_telegram(empty))
        missing = build_digest("2026-11-25", None, None, HEALTHY, HEALTHY)
        self.assertIn("strategy report unavailable", format_telegram(missing))

    def test_format_telegram_includes_money_and_recommendations(self):
        digest = SanitizeTests().digest_with_private_detail()
        text = format_telegram(digest)
        self.assertIn("-$3.42", text)
        self.assertIn("11/60 paired sessions", text)
        self.assertIn("Recommendations:", text)
        self.assertIn("promotion: blocked", text)


class OutputTests(unittest.TestCase):
    def test_write_outputs_builds_desc_sorted_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_outputs({"schema": "dt-daily-public-v1", "date": "2026-11-24"}, out)
            result = write_outputs({"schema": "dt-daily-public-v1",
                                    "date": "2026-11-25"}, out)
            index = json.loads((out / "index.json").read_text())
            self.assertEqual(index["latest"], "2026-11-25")
            self.assertEqual(index["dates"], ["2026-11-25", "2026-11-24"])
            self.assertTrue(Path(result["report"]).is_file())


if __name__ == "__main__":
    unittest.main()
