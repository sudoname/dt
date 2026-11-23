import math
import unittest
from datetime import datetime, timezone

from nn_forecast import DEFAULT_MODEL, ForecastUnavailable, NeuralForecast, neural_direction
from paired_report import compare
from tests.test_paper_service import NOW, bars


class PairedTests(unittest.TestCase):
    def test_frozen_forecast_uses_completed_bars_at_signal(self):
        model = NeuralForecast(DEFAULT_MODEL)
        first = model.predict(bars(), NOW, "2026-11-23T14:50:00+00:00")
        extra = bars() + [{"t": "2026-11-23T14:50:00+00:00", "c": 200, "o": 200,
                           "h": 201, "l": 199, "v": 1000}]
        self.assertEqual(first, model.predict(extra, NOW,
                                              "2026-11-23T14:50:00+00:00"))
        self.assertAlmostEqual(sum(first[k] for k in ("p_up", "p_down", "p_neutral")), 1)
        self.assertTrue(math.isfinite(first["predicted_spy_price"]))
        with self.assertRaises(ForecastUnavailable):
            model.predict(bars()[:19], NOW, "2026-11-23T14:50:00+00:00")
        self.assertEqual(neural_direction({"p_up": .4, "p_down": .38,
                                           "p_neutral": .22}), "abstain")

    def test_only_complete_fee_linked_sessions_can_promote(self):
        rows, intents = [], []
        for day in ("2026-11-23", "2026-11-24"):
            for arm in ("", ":neural"):
                cid = f"SPY:{day}:orb{arm}"
                rows.append({"component": "entry", "kind": "candidate",
                             "candidate_id": cid, "payload": {
                                 "forecast": {"model_sha256": "a" * 64} if arm else None}})
                entry, exit_id = cid + ":entry", cid + ":exit"
                rows.append({"component": "broker", "kind": "order_link",
                             "candidate_id": cid, "payload": {"account": "paper",
                              "symbol": "SPY261125C00100000",
                              "entry_order_ids": [entry], "exit_order_ids": [exit_id]}})
                intents.append({"candidate": cid, "phase": "entry",
                                "order": {"filled_qty": "1", "status": "filled"}})
                for oid, side, price in ((entry, "buy", "1.20"),
                                         (exit_id, "sell", "1.50" if arm else "1.10")):
                    rows.append({"component": "broker", "kind": "account_activity",
                                 "payload": {"id": oid + ":fill", "activity_type": "FILL",
                                  "order_id": oid, "side": side, "qty": "1", "price": price,
                                  "symbol": "SPY261125C00100000"}})
                    rows.append({"component": "broker", "kind": "account_activity",
                                 "payload": {"id": oid + ":fee", "activity_type": "FEE",
                                  "order_id": oid, "net_amount": "-0.01"}})
        coverage = {"2026-11-23": True, "2026-11-24": True}
        report = compare(rows, intents, capture_coverage=coverage,
                         min_sessions=2, min_entry_fills=4)
        self.assertEqual(report["promotion"], "eligible")
        self.assertEqual(report["totals_after_order_fees"]["neural"], 59.96)
        protocol = {"start_date": "2026-11-23", "review_date": "2026-12-01",
                    "model_sha256": "a" * 64, "minimum_complete_sessions": 2,
                    "minimum_exact_entry_fills": 4}
        self.assertEqual(compare(rows, intents, capture_coverage=coverage, protocol=protocol,
                                 min_sessions=2, min_entry_fills=4,
                                 review_as_of="2026-11-30")["promotion"], "blocked")
        self.assertEqual(compare(rows, intents, capture_coverage=coverage, protocol=protocol,
                                 min_sessions=2, min_entry_fills=4,
                                 review_as_of="2026-12-01")["promotion"], "eligible")
        self.assertEqual(compare(rows, intents, capture_coverage=coverage,
                                 protocol={**protocol, "model_sha256": "b" * 64},
                                 min_sessions=2, min_entry_fills=4,
                                 review_as_of="2026-12-01")["promotion"], "blocked")
        rows.pop()  # Missing one fee makes the session unresolved, blocking promotion.
        self.assertEqual(compare(rows, intents, capture_coverage=coverage,
                                 min_sessions=2, min_entry_fills=4)
                         ["promotion"], "blocked")
        rows.append({"component": "broker", "kind": "account_activity",
                     "payload": {"id": "new-fee", "activity_type": "FEE",
                     "order_id": "SPY:2026-11-24:orb:neural:exit", "net_amount": "-0.01"}})
        self.assertEqual(compare(rows, intents, min_sessions=2, min_entry_fills=4)
                         ["promotion"], "blocked")  # No independent quote capture.

    def test_frozen_forward_date_and_artifact_block_early_or_changed_models(self):
        protocol = {"start_date": "2026-11-24", "review_date": "2027-04-01",
                    "model_sha256": "a" * 64, "minimum_complete_sessions": 1,
                    "minimum_exact_entry_fills": 0}
        early = compare([], [], capture_coverage={"2026-11-23": True},
                        min_sessions=1, min_entry_fills=0, protocol=protocol,
                        review_as_of="2026-11-25")
        self.assertEqual(early["candidate_sessions"], 0)
        self.assertEqual(early["excluded_pre_protocol_sessions"], 1)
        self.assertEqual(early["promotion"], "blocked")


if __name__ == "__main__":
    unittest.main()
