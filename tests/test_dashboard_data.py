import json
import unittest
from html.parser import HTMLParser
from datetime import datetime, timezone
from pathlib import Path

from dashboard_data import _daily_section, build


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
                         "options-tournament-rows", "options-tournament-note",
                         "paper-strategy-rows", "strategy-decisions",
                         "basket-holdout", "registered-studies", "forward-evidence", "promotion-badge", "forward-ready",
                         "forward-missed", "daily-report", "daily-decision-rows",
                         "daily-recommendations",
                         "daily-archive-select"}.issubset(parser.ids))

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
        basket = json.loads((ROOT / "results/research/multi_symbol_orb.json").read_text())
        result = build(benchmark, validation, protocol, shadow=shadow, basket=basket,
                       registry={"studies": [{"private": "PRIVATE_REGISTRY_ROW"}]},
                       execution=execution, generated_at=datetime(2026, 11, 24,
                                                       tzinfo=timezone.utc))
        serialized = json.dumps(result)
        self.assertEqual(result["historical"]["study_registry"], {"count": 1})
        self.assertNotIn("PRIVATE_REGISTRY_ROW", serialized)
        self.assertNotIn("membership", serialized)
        self.assertEqual(result["historical"]["multi_symbol_orb"]["net_usd_5bps"],
                         basket["pooled"]["holdout"]["by_assumed_bps"]["5"]["net_usd"])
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

    def test_options_tournament_export_is_aggregate_only_and_pair_checked(self):
        benchmark = json.loads((ROOT / "results/breakout_benchmark.json").read_text())
        validation = json.loads((ROOT / "results/validation.json").read_text())
        protocol = json.loads((ROOT / "forward_protocol.json").read_text())
        sha = "a" * 64
        holdout = {"n_selected": 7, "n_filled": 7, "n_resolved": 7,
                   "net_usd": 231.59, "mean_usd": 33.08, "win_rate": 0.8571,
                   "unresolved_selected": 0,
                   "net_usd_by_friction": {"1.0": {"net_usd": 231.59},
                                           "2.0": {"net_usd": 196.91}},
                   "selected_days": ["PRIVATE_DAY"],
                   "contracts": ["SPY261127C00703000"]}
        tournament = {
            "schema": "dt-options-tournament-v1",
            "dataset": {"path": "results/private/ml_dataset.jsonl",
                        "rows": 7884, "sha256": sha},
            "leaderboard_holdout": [
                {"arm": "lightgbm", "holdout_net_usd": 231.59,
                 "holdout_n_selected": 7, "holdout_unresolved_selected": 0}],
            "arms": {"lightgbm": {"cohorts": {
                "validation": {"net_usd": -42.5}, "holdout": holdout}}},
        }
        stats = {"schema": "dt-options-validation-v1",
                 "dataset": {"sha256": sha}, "holdout_days": 220,
                 "n_tested_arms": 8, "n_boot": 10000, "alpha": 0.05,
                 "bootstrap_holdout": {"lightgbm": {
                     "p_bonferroni": 0.8384, "significant_bonferroni": False,
                     "ci95_usd": [-120.56, 604.04]}},
                 "verdict": {"any_tested_arm_significant_bonferroni": False,
                             "significant_arms": []}}
        result = build(benchmark, validation, protocol,
                       options_tournament=tournament, options_validation=stats)
        serialized = json.dumps(result)
        self.assertNotIn("PRIVATE_DAY", serialized)
        self.assertNotIn("SPY261127C00703000", serialized)
        self.assertNotIn("ml_dataset.jsonl", serialized)
        self.assertNotIn(sha, serialized)
        block = result["historical"]["options_tournament"]
        self.assertEqual(block["promotion"], "blocked")
        self.assertFalse(block["any_tested_arm_significant_bonferroni"])
        self.assertEqual(block["dataset_sha256_prefix"], "a" * 12)
        row = block["arms"][0]
        self.assertEqual((row["arm"], row["holdout_net_usd"],
                          row["validation_net_usd"],
                          row["holdout_net_usd_2x_friction"],
                          row["p_bonferroni"], row["significant_bonferroni"],
                          row["ci95_usd"]),
                         ("lightgbm", 231.59, -42.5, 196.91,
                          0.8384, False, [-120.56, 604.04]))
        mismatched = dict(stats, dataset={"sha256": "b" * 64})
        unpaired = build(benchmark, validation, protocol,
                         options_tournament=tournament,
                         options_validation=mismatched)
        self.assertIsNone(unpaired["historical"]["options_tournament"])
        self.assertIsNone(build(benchmark, validation, protocol)
                          ["historical"]["options_tournament"])

    def test_daily_section_is_sanitized(self):
        latest = {"schema": "dt-daily-public-v1", "date": "2026-11-25",
                  "generated_at_utc": "2026-11-25T22:10:00+00:00",
                  "today": {"had_signal": True,
                            "decisions": [{"strategy": "baseline", "action": "trade",
                                           "direction": "call",
                                           "state": "fill_backed_after_order_fees",
                                           "secret": "PRIVATE_EXTRA"}]},
                  "gate": {"paired_complete_sessions": 12, "required_sessions": 60,
                           "entry_fills": 20, "required_entry_fills": 100,
                           "review_date": "2027-02-26", "days_until_review": 93,
                           "promotion": "blocked",
                           "totals_after_order_fees": {"baseline": -12.3}},
                  "health": {"paper_ok": True, "capture_ok": False},
                  "recommendations": [
                      {"severity": "warn", "text": "lost $9 today"},
                      {"severity": "info", "text": "quiet session"}]}
        index = {"dates": ["2026-11-25", "2026-11-24"]}
        section = _daily_section(latest, index)
        serialized = json.dumps(section)
        self.assertNotIn("$", serialized)
        self.assertNotIn("PRIVATE_EXTRA", serialized)
        self.assertNotIn("totals_after_order_fees", serialized)
        self.assertEqual(section["latest"]["gate"]["paired_complete_sessions"], 12)
        self.assertEqual([r["text"] for r in section["latest"]["recommendations"]],
                         ["quiet session"])
        self.assertEqual(section["archive_dates"], ["2026-11-25", "2026-11-24"])
        self.assertIsNone(_daily_section({"schema": "wrong"}, index))
        self.assertIsNone(_daily_section(None, index))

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
