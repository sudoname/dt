import json
import unittest
from html.parser import HTMLParser
from datetime import datetime, timezone
from pathlib import Path

from dashboard_data import build


ROOT = Path(__file__).resolve().parents[1]


class DashboardDataTests(unittest.TestCase):
    def test_public_page_has_distinct_research_and_forward_mounts(self):
        class IDs(HTMLParser):
            ids = []
            def handle_starttag(self, tag, attrs):
                self.ids.extend(v for k, v in attrs if k == "id")
        parser = IDs()
        parser.feed((ROOT / "index.html").read_text())
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue({"research-model-rows", "forward-evidence", "promotion-badge",
                         "forward-ready", "forward-missed"}.issubset(parser.ids))

    def test_public_summary_distinguishes_history_and_omits_private_rows(self):
        benchmark = json.loads((ROOT / "results/breakout_benchmark.json").read_text())
        validation = json.loads((ROOT / "results/validation.json").read_text())
        protocol = json.loads((ROOT / "forward_protocol.json").read_text())
        shadow = {"sessions": [{"candidate_id": "SPY:2026-11-24:orb",
                   "contract_coverage": [{"symbol": "PRIVATE_CONTRACT", "state": "unresolved"}],
                   "quote_path_replay": {"orb_atm": {"state": "missed_limit", "entry_limit": 1.22}}}]}
        execution = {"orders": [{"candidate_id": "SPY:2026-11-24:orb",
                      "order_id": "PRIVATE_ORDER", "quote_feed": "indicative",
                      "state": "paper_fill_quote_comparable", "weighted_paper_fill": 1.21}]}
        result = build(benchmark, validation, protocol, shadow=shadow,
                       execution=execution, generated_at=datetime(2026, 11, 24,
                                                       tzinfo=timezone.utc))
        serialized = json.dumps(result)
        self.assertNotIn("PRIVATE_CONTRACT", serialized)
        self.assertNotIn("PRIVATE_ORDER", serialized)
        self.assertNotIn("candidate_id", serialized)
        self.assertNotIn("weighted_paper_fill", serialized)
        self.assertNotIn("entry_limit", serialized)
        self.assertEqual(result["historical"]["models"][0]["holdout"]["selected"], 7)
        self.assertEqual(result["forward"]["quote_path_states"]["missed_limit"], 1)
        self.assertEqual(result["forward"]["promotion"], "blocked")

    def test_stale_paired_report_cannot_change_public_promotion(self):
        benchmark = json.loads((ROOT / "results/breakout_benchmark.json").read_text())
        validation = json.loads((ROOT / "results/validation.json").read_text())
        protocol = json.loads((ROOT / "forward_protocol.json").read_text())
        report = build(benchmark, validation, protocol, paired={"promotion": "eligible",
                       "protocol": {"sha256": "stale"}, "candidate_sessions": 999,
                       "paired_complete_sessions": 999, "entry_fills": 999})
        self.assertIsNone(report["forward"]["candidate_sessions"])
        self.assertEqual(report["forward"]["promotion"], "blocked")


if __name__ == "__main__":
    unittest.main()
