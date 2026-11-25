"""Per-strategy paper decision and exact-order profitability report."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

TERMINAL = {"filled", "canceled", "expired", "rejected", "done_for_day"}


def _filled_qty(intent):
    try:
        return float((intent.get("order") or {}).get("filled_qty") or 0)
    except (TypeError, ValueError):
        return None


def build_report(decisions, intents, audit):
    outcomes = {row["candidate_id"]: row for row in audit.get("decisions", [])}
    by_candidate = defaultdict(list)
    for intent in intents:
        by_candidate[intent["candidate_id"]].append(intent)
    rows = []
    for decision in sorted(decisions, key=lambda row: (row["decision_at"], row["candidate_id"])):
        candidate = decision["candidate_id"]
        state = "unresolved"
        pnl = None
        reason = None
        if decision["action"] == "abstain":
            state, pnl = "abstain", 0.0
        else:
            outcome = outcomes.get(candidate)
            entries = [row for row in by_candidate[candidate] if row["phase"] == "entry"]
            if outcome and outcome["state"] == "fill_backed_after_order_fees":
                state, pnl = outcome["state"], float(outcome["pnl_after_fees"])
            elif outcome:
                state, reason = outcome["state"], outcome.get("reason")
            elif entries and all((row.get("order") or {}).get("status") in TERMINAL and
                                 _filled_qty(row) == 0 for row in entries):
                state, pnl = "missed_fill", 0.0
            elif not entries:
                state, reason = "not_submitted", "paper order absent"
            else:
                reason = "entry open, partially filled, or exit unresolved"
        rows.append({
            "candidate_id": candidate,
            "strategy": decision["strategy"],
            "decision_at": decision["decision_at"],
            "action": decision["action"],
            "direction": decision["direction"],
            "model_sha256": decision.get("model_sha256"),
            "state": state,
            "reason": reason,
            "pnl_after_order_fees": pnl,
        })

    strategies = {}
    for strategy in sorted({row["strategy"] for row in rows}):
        own = [row for row in rows if row["strategy"] == strategy]
        complete = [row for row in own if row["pnl_after_order_fees"] is not None]
        unresolved = [row for row in own if row["pnl_after_order_fees"] is None]
        strategies[strategy] = {
            "decisions": len(own),
            "trades": sum(row["action"] == "trade" for row in own),
            "abstentions": sum(row["state"] == "abstain" for row in own),
            "missed_fills": sum(row["state"] == "missed_fill" for row in own),
            "exact_after_fee_outcomes": sum(
                row["state"] == "fill_backed_after_order_fees" for row in own),
            "unresolved": len(unresolved),
            "resolved_after_fee_pnl": round(sum(
                row["pnl_after_order_fees"] for row in complete), 6),
            "complete_after_fee_pnl": (round(sum(
                row["pnl_after_order_fees"] for row in complete), 6)
                if not unresolved else None),
        }
    return {
        "schema": "dt-paper-strategy-report-v1",
        "strategies": strategies,
        "decisions": rows,
        "promotion": "blocked" if any(value["unresolved"] for value in
                                      strategies.values()) else "not_evaluated",
        "note": "Abstentions and missed fills are zero; unresolved or fee-unknown outcomes block profitability claims.",
    }


def _load(ledger):
    tables = {row[0] for row in ledger.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "paper_decisions" not in tables:
        return [], []
    decisions = [dict(zip(("candidate_id", "strategy", "decision_at", "action",
                           "direction", "model_sha256", "payload_json"), row))
                 for row in ledger.db.execute(
                     "SELECT candidate_id,strategy,decision_at,action,direction,"
                     "model_sha256,payload_json FROM paper_decisions")]
    for row in decisions:
        row["payload"] = json.loads(row.pop("payload_json"))
    intents = [dict(zip(("client_order_id", "candidate_id", "phase", "contract",
                         "qty", "created_at", "plan_json", "order_json"), row))
               for row in ledger.db.execute(
                   "SELECT client_order_id,candidate_id,phase,contract,qty,created_at,"
                   "plan_json,order_json FROM paper_intents")]
    for row in intents:
        row["plan"] = json.loads(row.pop("plan_json"))
        raw = row.pop("order_json")
        row["order"] = json.loads(raw) if raw else None
    return decisions, intents


def main(argv=None):
    from forward_capture import Ledger
    from forward_report import reconcile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/strategy_paper_report.json"))
    args = parser.parse_args(argv)
    ledger = Ledger(args.db)
    try:
        events = list(ledger.rows())
        decisions, intents = _load(ledger)
        report = build_report(decisions, intents, reconcile(events))
    finally:
        ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"strategies": report["strategies"],
                      "promotion": report["promotion"]}))


if __name__ == "__main__":
    main()
