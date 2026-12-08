"""Exact-order paper fill audit; modeled marks never become broker outcomes."""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from forward_capture import Ledger


def number(value, *, positive=False):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and (not positive or result > 0) else None


def reconcile(rows):
    """Match candidate order links to unique broker execution IDs and fees."""
    activities = [r["payload"] for r in rows
                  if r["component"] == "broker" and r["kind"] == "account_activity"]
    links = [r for r in rows if r["component"] == "broker" and r["kind"] == "order_link"]
    fills, fees = defaultdict(list), defaultdict(list)
    invalid = Counter()
    seen_activity = {}
    ambiguous_orders = set()
    unique = []
    for a in activities:
        aid = a.get("id")
        if not aid:
            invalid["missing_activity_id"] += 1
            continue
        if aid in seen_activity:
            if a != seen_activity[aid]:
                invalid["conflicting_activity_id"] += 1
                ambiguous_orders.update(str(x) for x in
                                        (a.get("order_id"), seen_activity[aid].get("order_id")) if x)
            continue
        seen_activity[aid] = a
        unique.append(a)
    # Broker FILL ids are "<timestamp>::<execution_id>"; per-execution (OCC)
    # fees reference that execution_id instead of an order_id, so fills must
    # be indexed before fees regardless of activity ordering.
    exec_order = {}
    for a in unique:
        typ = str(a.get("activity_type") or a.get("type") or "").upper()
        if typ != "FILL":
            continue
        oid = a.get("order_id")
        qty, price = number(a.get("qty"), positive=True), number(a.get("price"), positive=True)
        if not oid or qty is None or price is None or a.get("side") not in ("buy", "sell"):
            invalid["invalid_fill"] += 1
            if oid:
                ambiguous_orders.add(str(oid))
            continue
        fills[str(oid)].append({"qty": qty, "price": price,
                                "side": a["side"], "symbol": a.get("symbol")})
        exec_id = str(a["id"]).rpartition("::")[2]
        if exec_id:
            prev = exec_order.setdefault(exec_id, str(oid))
            if prev != str(oid):
                ambiguous_orders.update(x for x in (prev, str(oid)) if x)
                exec_order[exec_id] = None
    unallocated_fee_usd = 0.0
    for a in unique:
        typ = str(a.get("activity_type") or a.get("type") or "").upper()
        if typ != "FEE":
            continue
        value = number(a.get("net_amount"))
        oid = a.get("order_id") or exec_order.get(str(a.get("execution_id") or ""))
        if oid and value is not None and value <= 0:
            fees[str(oid)].append(-value)
        else:
            invalid["unallocated_or_invalid_fee"] += 1
            if oid:
                ambiguous_orders.add(str(oid))
            elif value is not None and value < 0:
                # Session-aggregate fees (CAT/ORF/TAF/REG) carry no order or
                # execution identity: reported in dollars, never guessed.
                unallocated_fee_usd += -value
    owners = defaultdict(set)
    link_counts = Counter(link["candidate_id"] for link in links)
    for link in links:
        p = link["payload"]
        for oid in p.get("entry_order_ids", []) + p.get("exit_order_ids", []):
            owners[str(oid)].add(link["candidate_id"])
    results = []
    for link in links:
        p = link["payload"]
        did = link["candidate_id"]
        entry = [str(x) for x in p.get("entry_order_ids", [])]
        exit_ids = [str(x) for x in p.get("exit_order_ids", [])]
        related = set(entry + exit_ids)
        a = [r for oid in entry for r in fills[oid]]
        b = [r for oid in exit_ids for r in fills[oid]]
        entry_qty = sum(r["qty"] for r in a)
        exit_qty = sum(r["qty"] for r in b)
        reason = None
        state = "unresolved"
        before = after = fee_total = None
        if not did or link_counts[did] != 1 or any(len(owners[oid]) != 1 for oid in related):
            reason = "ambiguous_decision_or_shared_order"
        elif p.get("account") != "paper":
            reason = "paper_account_link_required"
        elif related & ambiguous_orders:
            reason = "conflicting_broker_activity_id"
        elif not entry or not exit_ids or len(related) != len(entry) + len(exit_ids):
            reason = "missing_or_duplicate_order_identity"
        elif not a or not b:
            reason = "entry_or_exit_fills_missing"
        elif any(r["side"] != "buy" for r in a) or any(r["side"] != "sell" for r in b):
            reason = "wrong_fill_direction"
        elif len({r["symbol"] for r in a + b}) != 1 or a[0]["symbol"] != p.get("symbol"):
            reason = "contract_mismatch"
        elif not math.isclose(entry_qty, exit_qty, abs_tol=1e-8):
            reason = "unmatched_position_quantity"
        else:
            before = round(100 * (sum(r["qty"] * r["price"] for r in b) -
                                  sum(r["qty"] * r["price"] for r in a)), 6)
            if all(oid in fees for oid in related):
                fee_total = round(sum(sum(fees[oid]) for oid in related), 6)
                after = round(before - fee_total, 6)
                state = "fill_backed_after_order_fees"
            else:
                state = "fill_backed_fee_unknown"
                reason = "order_linked_fee_missing"
        results.append({"candidate_id": did, "state": state, "reason": reason,
                        "entry_qty": entry_qty, "exit_qty": exit_qty,
                        "unmatched_qty": round(max(entry_qty - exit_qty, 0), 8),
                        "pnl_before_fees": before, "order_linked_fees": fee_total,
                        "pnl_after_fees": after})
    counts = Counter(r["state"] for r in results)
    return {"decisions": results, "counts": dict(counts),
            "unallocated_or_invalid_activities": dict(invalid),
            "unallocated_fee_usd": round(unallocated_fee_usd, 6),
            "sum_after_order_fees": round(sum(r["pnl_after_fees"] or 0 for r in results), 6),
            "note": "Only paper FILL/FEE rows with exact identities (order_id, or the "
                    "broker execution_id a FILL id carries); session-aggregate fees are "
                    "reported unallocated, never guessed onto orders."}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    ap.add_argument("--out", type=Path, default=Path("results/forward_audit.json"))
    args = ap.parse_args(argv)
    ledger = Ledger(args.db)
    try:
        report = reconcile(list(ledger.rows()))
    finally:
        ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"counts": report["counts"],
                      "sum_after_order_fees": report["sum_after_order_fees"]}))


if __name__ == "__main__":
    main()
