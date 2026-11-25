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
        self.assertTrue({"research-model-rows", "profitability-model-rows",
                         "paper-strategy-rows", "strategy-decisions",
                         "forward-evidence", "promotion-badge", "forward-ready",
                         "forward-missed"}.issubset(parser.ids))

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

    def test_profitability_and_paper_strategy_exports_are_aggregate_only(self):
        benchmark = json.loads((ROOT / "results/breakout_benchmark.json").read_text())
        validation = json.loads((ROOT / "results/validation.json").read_text())
        protocol = json.loads((ROOT / "forward_protocol.json").read_text())
        phase = {
            "sessions": 40, "selected": 10, "abstained": 30, "coverage": .25,
            "correct_selected": 6, "direction_accuracy_selected": .6,
            "underlying_net_proxy_total_bps": 12.34,
            "underlying_net_proxy_mean_per_session_bps": .3085,
            "underlying_net_proxy_win_rate_selected": .6,
            "underlying_net_proxy_max_drawdown_bps": 7.5,
            "underlying_net_proxy_mean_95pct_lower_bps": -.2,
        }
        tournament = {
            "schema": "dt-profitability-tournament-v1",
            "config": {"underlying_round_trip_cost_bps": 10},
            "models": {
                "lightgbm": {
                    "model_sha256": "abcdef1234567890",
                    "holdout": {**phase, "orb_same_sessions": phase},
                }
            },
        }
        strategies = {
            "schema": "dt-paper-strategy-report-v1",
            "strategies": {
                "lightgbm": {
                    "decisions": 3, "trades": 2, "abstentions": 1,
                    "missed_fills": 0, "exact_after_fee_outcomes": 1,
                    "unresolved": 1, "resolved_after_fee_pnl": 999.25,
                    "complete_after_fee_pnl": None,
                }
            },
            "decisions": [{"candidate_id": "PRIVATE_CANDIDATE",
                           "model_sha256": "PRIVATE_FULL_SHA"}],
        }
        result = build(benchmark, validation, protocol, tournament=tournament,
                       strategies=strategies)
        serialized = json.dumps(result)
        self.assertNotIn("PRIVATE_CANDIDATE", serialized)
        self.assertNotIn("PRIVATE_FULL_SHA", serialized)
        self.assertNotIn("resolved_after_fee_pnl", serialized)
        self.assertNotIn("999.25", serialized)
        rows = result["historical"]["profitability_tournament"]["models"]
        self.assertEqual([row["name"] for row in rows],
                         ["ORB reference", "LightGBM"])
        paper = result["forward"]["strategy_comparison"][0]
        self.assertEqual(paper["decisions"], 3)
        self.assertEqual(paper["pnl_state"], "blocked")
        self.assertEqual(result["forward"]["strategy_unresolved"], 1)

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
