"""Read-only paper fill versus contemporaneous quoted bid/ask diagnostics."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from forward_capture import Ledger
from forward_report import number, reconcile


def compare(rows, *, max_quote_lag=30):
    submitted = {}
    quotes, fills = defaultdict(list), defaultdict(list)
    for e in rows:
        if e["component"] == "broker" and e["kind"] == "order_submitted":
            order = e["payload"].get("order") or {}
            if order.get("id"):
                submitted[str(order["id"])] = e
        elif e["component"] == "scanner" and e["kind"] == "option_quote":
            quotes[(e["candidate_id"], e["payload"].get("contract"))].append(e)
        elif e["component"] == "broker" and e["kind"] == "account_activity":
            a = e["payload"]
            if str(a.get("activity_type") or "").upper() == "FILL" and a.get("order_id"):
                fills[str(a["order_id"])].append(e)
    outcomes = []
    for oid, submit in sorted(submitted.items()):
        order = submit["payload"]["order"]
        candidate, symbol = submit["candidate_id"], order.get("symbol")
        at = datetime.fromisoformat(submit["observed_at"])
        nearby = [q for q in quotes[(candidate, symbol)] if
                  datetime.fromisoformat(q["observed_at"]) <= at and
                  (at - datetime.fromisoformat(q["observed_at"])).total_seconds() <= max_quote_lag]
        q = max(nearby, key=lambda x: x["observed_at"]) if nearby else None
        market = q["payload"]["quote"] if q else {}
        source_at = datetime.fromisoformat(q["source_at"]) if q and q["source_at"] else None
        valid_quote = (source_at is not None and 0 <= (at - source_at).total_seconds() <= max_quote_lag
                       and number(market.get("bp"), positive=True) is not None and
                       number(market.get("ap"), positive=True) is not None and
                       number(market["ap"]) >= number(market["bp"]))
        batch = fills[oid]
        quantities = [number(f["payload"].get("qty"), positive=True) for f in batch]
        prices = [number(f["payload"].get("price"), positive=True) for f in batch]
        if any(x is None for x in quantities + prices):
            state = "invalid_fill"
        elif not batch:
            state = "unfilled"
        elif not valid_quote:
            state = "fill_quote_unresolved"
        elif any(f["payload"].get("symbol") != symbol or
                 f["payload"].get("side") != order.get("side") for f in batch):
            state = "fill_order_mismatch"
        else:
            state = "paper_fill_quote_comparable"
        qty = sum(quantities) if all(x is not None for x in quantities) else None
        weighted = sum(a * b for a, b in zip(quantities, prices)) / qty if qty else None
        reference = number(market.get("ap" if order.get("side") == "buy" else "bp")) if valid_quote else None
        # A positive number means the paper fill was worse than the observed
        # quote. This is a diagnostic, not a prediction of live slippage.
        cost = (round(100 * qty * ((weighted - reference) if order.get("side") == "buy"
                                   else (reference - weighted)), 2)
                if state == "paper_fill_quote_comparable" else None)
        times = [f["source_at"] for f in batch if f.get("source_at")]
        latency = (min((datetime.fromisoformat(t) - at).total_seconds() for t in times)
                   if len(times) == len(batch) and batch else None)
        outcomes.append({"candidate_id": candidate, "order_id": oid, "symbol": symbol,
                         "side": order.get("side"), "state": state,
                         "quote_feed": q["payload"].get("feed") if q else None,
                         "quote_age_seconds": round((at - source_at).total_seconds(), 2) if source_at else None,
                         "quoted_bid": number(market.get("bp")),
                         "quoted_ask": number(market.get("ap")),
                         "filled_qty": qty, "weighted_paper_fill": weighted,
                         "paper_fill_vs_quote_cost_dollars": cost,
                         "first_fill_latency_seconds": latency if latency is not None and latency >= 0 else None})
    return {"orders": outcomes, "states": dict(Counter(o["state"] for o in outcomes)),
            "by_feed": {feed: {"comparable_orders": sum(o["state"] == "paper_fill_quote_comparable"
                         for o in outcomes if o["quote_feed"] == feed),
                         "paper_fill_vs_quote_cost_dollars": round(sum(
                         o["paper_fill_vs_quote_cost_dollars"] or 0 for o in outcomes
                         if o["quote_feed"] == feed), 2)}
                         for feed in sorted({o["quote_feed"] for o in outcomes if o["quote_feed"]})},
            "fill_backed_after_order_fees": reconcile(rows)["sum_after_order_fees"],
            "note": "Paper fills are simulated. Indicative quotes are modified; OPRA requires entitlement. "
                    "No quote comparison or assumed limit crossing is live execution proof."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--out", type=Path, default=Path("results/execution_quality.json"))
    args = parser.parse_args(argv)
    ledger = Ledger(args.db)
    try:
        report = compare(list(ledger.rows()))
    finally:
        ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"states": report["states"], "by_feed": report["by_feed"]}))


if __name__ == "__main__":
    main()
