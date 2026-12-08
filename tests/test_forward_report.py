import unittest
from forward_report import reconcile


def row(component, kind, payload, candidate_id="SPY:2026-11-23"):
    return {"component": component, "kind": kind, "payload": payload,
            "candidate_id": candidate_id}


class PaperAuditTests(unittest.TestCase):
    def setUp(self):
        self.link = row("broker", "order_link", {"account": "paper",
                        "symbol": "SPY261127C00600000", "entry_order_ids": ["in"],
                        "exit_order_ids": ["out"]})
        self.fills = [row("broker", "account_activity", x) for x in (
            {"id": "f1", "activity_type": "FILL", "order_id": "in", "symbol": "SPY261127C00600000", "side": "buy", "qty": "2", "price": "1.50"},
            {"id": "f2", "activity_type": "FILL", "order_id": "out", "symbol": "SPY261127C00600000", "side": "sell", "qty": "2", "price": "2.00"},
            {"id": "c1", "activity_type": "FEE", "order_id": "in", "net_amount": "-0.10"},
            {"id": "c2", "activity_type": "FEE", "order_id": "out", "net_amount": "-0.20"})]

    def test_exact_fills_and_both_fees(self):
        report = reconcile([self.link] + self.fills)
        decision = report["decisions"][0]
        self.assertEqual(decision["state"], "fill_backed_after_order_fees")
        self.assertEqual(decision["pnl_after_fees"], 99.7)
        self.assertEqual(reconcile([self.link] + self.fills + self.fills)["sum_after_order_fees"], 99.7)

    def test_missing_fee_and_partial_exit_never_count_as_after_fee(self):
        no_exit_fee = reconcile([self.link] + self.fills[:-1])["decisions"][0]
        self.assertEqual(no_exit_fee["state"], "fill_backed_fee_unknown")
        partial = [dict(r) for r in self.fills]
        partial[1] = row("broker", "account_activity", {**partial[1]["payload"], "qty": "1"})
        outcome = reconcile([self.link] + partial)["decisions"][0]
        self.assertEqual((outcome["state"], outcome["unmatched_qty"]), ("unresolved", 1))

    def test_execution_id_fee_links_without_order_id(self):
        # Live broker shape: FILL id "<ts>::<execution_id>"; OCC fee carries
        # only execution_id. The join is broker-given and exact.
        fills = [row("broker", "account_activity", x) for x in (
            {"id": "20261125::e-in", "activity_type": "FILL", "order_id": "in",
             "symbol": "SPY261127C00600000", "side": "buy", "qty": "2", "price": "1.50"},
            {"id": "20261125::e-out", "activity_type": "FILL", "order_id": "out",
             "symbol": "SPY261127C00600000", "side": "sell", "qty": "2", "price": "2.00"},
            {"id": "c1", "activity_type": "FEE", "activity_sub_type": "OCC",
             "execution_id": "e-in", "net_amount": "-0.10"},
            {"id": "c2", "activity_type": "FEE", "activity_sub_type": "OCC",
             "execution_id": "e-out", "net_amount": "-0.20"})]
        report = reconcile([self.link] + fills)
        decision = report["decisions"][0]
        self.assertEqual(decision["state"], "fill_backed_after_order_fees")
        self.assertEqual(decision["order_linked_fees"], 0.3)
        self.assertEqual(decision["pnl_after_fees"], 99.7)
        self.assertEqual(report["unallocated_fee_usd"], 0.0)
        # Fee arriving before its fill still links (multi-pass indexing).
        self.assertEqual(reconcile([self.link] + fills[::-1])
                         ["decisions"][0]["pnl_after_fees"], 99.7)

    def test_session_aggregate_fee_reported_never_guessed(self):
        aggregate = row("broker", "account_activity",
                        {"id": "agg1", "activity_type": "FEE",
                         "activity_sub_type": "CAT", "net_amount": "-0.28"})
        report = reconcile([self.link] + self.fills + [aggregate])
        self.assertEqual(report["decisions"][0]["pnl_after_fees"], 99.7)
        self.assertEqual(report["unallocated_fee_usd"], 0.28)
        self.assertEqual(report["unallocated_or_invalid_activities"],
                         {"unallocated_or_invalid_fee": 1})
        bare = reconcile([self.link] + self.fills[:2] + [aggregate])["decisions"][0]
        self.assertEqual(bare["state"], "fill_backed_fee_unknown")

    def test_conflicting_execution_id_poisons_orders(self):
        fills = [row("broker", "account_activity", x) for x in (
            {"id": "t1::e9", "activity_type": "FILL", "order_id": "in",
             "symbol": "SPY261127C00600000", "side": "buy", "qty": "2", "price": "1.50"},
            {"id": "t2::e9", "activity_type": "FILL", "order_id": "out",
             "symbol": "SPY261127C00600000", "side": "sell", "qty": "2", "price": "2.00"})]
        outcome = reconcile([self.link] + fills)["decisions"][0]
        self.assertEqual(outcome["reason"], "conflicting_broker_activity_id")

    def test_shared_order_and_conflicting_execution_rejected(self):
        another = row("broker", "order_link", {**self.link["payload"]}, candidate_id="SPY:other")
        report = reconcile([self.link, another] + self.fills)
        self.assertEqual(report["counts"], {"unresolved": 2})
        conflict = row("broker", "account_activity", {**self.fills[0]["payload"], "qty": "1"})
        outcome = reconcile([self.link] + self.fills + [conflict])["decisions"][0]
        self.assertEqual(outcome["reason"], "conflicting_broker_activity_id")


if __name__ == "__main__":
    unittest.main()
