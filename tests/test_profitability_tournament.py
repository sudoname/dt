import json
import tempfile
import unittest
from pathlib import Path

from nn_forecast import NeuralForecast
from profitability_tournament import TournamentConfig, profitability_metrics, tournament
from research_forecast import ResearchForecast


class ProfitabilityTournamentTests(unittest.TestCase):
    def test_abstentions_are_zero_and_selected_trades_pay_cost(self):
        rows = [
            {"direction": "call", "baseline": "call", "actual_return_bps": 30},
            {"direction": "put", "baseline": "call", "actual_return_bps": -20},
            {"direction": "abstain", "baseline": "put", "actual_return_bps": 100},
        ]
        config = TournamentConfig(underlying_round_trip_cost_bps=10,
                                  bootstrap_draws=100, bootstrap_seed=7)
        score = profitability_metrics(rows, config)
        self.assertEqual(score["selected"], 2)
        self.assertEqual(score["abstained"], 1)
        self.assertEqual(score["underlying_net_proxy_total_bps"], 30)
        self.assertEqual(score["correct_selected"], 2)
        self.assertIn("not option P&L", score["evidence_boundary"])

    def test_losing_trade_and_cost_are_not_hidden(self):
        rows = [{"direction": "call", "baseline": "call",
                 "actual_return_bps": -15}]
        score = profitability_metrics(rows, TournamentConfig(
            underlying_round_trip_cost_bps=10, bootstrap_draws=50))
        self.assertEqual(score["underlying_net_proxy_total_bps"], -25)
        self.assertEqual(score["underlying_net_proxy_win_rate_selected"], 0)

    def test_full_tournament_builds_all_models_without_changing_frozen_arm(self):
        frozen = NeuralForecast().sha256
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = tournament("data/spy_1min.csv", root / "report.json",
                                root / "models", TournamentConfig(bootstrap_draws=100))
            self.assertEqual(set(report["models"]),
                             {"logistic_ridge", "lightgbm", "breakout_mlp"})
            self.assertTrue(report["promotion"].startswith("blocked"))
            for model in report["models"].values():
                provider = ResearchForecast(model["artifact"])
                self.assertEqual(provider.sha256, model["model_sha256"])
            self.assertEqual(NeuralForecast().sha256, frozen)

    def test_protocol_cannot_modify_current_forward_cohort(self):
        protocol = json.loads(Path("profitability_protocol.json").read_text())
        self.assertEqual(protocol["status"], "paper_eligible_unfrozen")
        self.assertTrue(protocol["paper_order_authorized"])
        self.assertFalse(protocol["live_order_authorized"])
        self.assertTrue(protocol["current_forward_protocol_unchanged"])
        self.assertTrue(protocol["required_forward_treatment"][
            "unresolved_blocks_promotion"])
        self.assertFalse(protocol["required_forward_treatment"][
            "mark_derived_results_can_promote"])


if __name__ == "__main__":
    unittest.main()
