"""Same-opportunity paper comparison and conservative neural promotion gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from forward_capture import Ledger
from forward_report import reconcile
from option_shadow import summarize as shadow_summarize
from paper_service import ET, State


def _lower_bound(values, *, seed=17):
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    draws = sorted(sum(rng.choice(values) for _ in values) for _ in range(2000))
    return round(draws[49], 2)  # 2.5th percentile, resampling paired sessions.


def compare(rows, intents, *, capture_coverage=None, min_sessions=60, min_entry_fills=100,
            protocol=None, review_as_of=None):
    audit = {d["candidate_id"]: d for d in reconcile(rows)["decisions"]}
    candidates = {r["candidate_id"]: r for r in rows
                  if r["component"] == "entry" and r["kind"] == "candidate"}
    by_candidate = {}
    for intent in intents:
        by_candidate.setdefault(intent["candidate"], []).append(intent)
    all_dates = sorted({cid.split(":")[1] for cid in candidates
                    if cid and cid.startswith("SPY:") and len(cid.split(":")) >= 3
                    and cid.endswith(":orb")} |
                   set(capture_coverage or {}))
    start_date = protocol["start_date"] if protocol else "0000-01-01"
    dates = [d for d in all_dates if d >= start_date]
    sessions = []
    model_ids = set()
    for day in dates:
        arms = {}
        for arm, suffix in (("baseline", ""), ("neural", ":neural")):
            cid = f"SPY:{day}:orb{suffix}"
            candidate = candidates.get(cid)
            own = by_candidate.get(cid, [])
            decision = audit.get(cid)
            if candidate and arm == "neural" and candidate["payload"].get("forecast"):
                model_ids.add(candidate["payload"]["forecast"].get("model_sha256"))
            if not candidate:
                state, pnl = "missing_candidate", None
            elif decision and decision["state"] == "fill_backed_after_order_fees":
                state, pnl = "fill_backed_after_order_fees", decision["pnl_after_fees"]
            elif decision:
                state, pnl = decision["state"], None
            elif any(float((i["order"] or {}).get("filled_qty") or 0) > 0 for i in own):
                state, pnl = "unresolved_open_or_unlinked_fill", None
            elif any((i["order"] or {}).get("status") not in
                     {"canceled", "expired", "rejected", "done_for_day"} for i in own):
                state, pnl = "unresolved_pending_order", None
            else:
                state, pnl = "abstained_or_unfilled", 0.0
            arms[arm] = {"candidate_id": cid, "state": state, "pnl_after_fees": pnl,
                         "entry_fills": sum(1 for i in own if i["phase"] == "entry" and
                                            float((i["order"] or {}).get("filled_qty") or 0) > 0)}
        sessions.append({"date": day, "capture_complete": bool((capture_coverage or {}).get(day)),
                         **arms,
                         "paired_delta": (round(arms["neural"]["pnl_after_fees"] -
                                                arms["baseline"]["pnl_after_fees"], 2)
                                          if all(arms[a]["pnl_after_fees"] is not None
                                                 for a in ("baseline", "neural")) else None)})
    complete = [s for s in sessions if s["paired_delta"] is not None]
    counts = Counter(a["state"] for s in sessions for a in (s["baseline"], s["neural"]))
    baseline = [s["baseline"]["pnl_after_fees"] for s in complete]
    neural = [s["neural"]["pnl_after_fees"] for s in complete]
    delta = [s["paired_delta"] for s in complete]
    entry_fills = sum(s[a]["entry_fills"] for s in complete for a in ("baseline", "neural"))
    eligible = (len(complete) >= min_sessions and entry_fills >= min_entry_fills
                and len(complete) == len(sessions) and len(model_ids) == 1
                and all(re.fullmatch(r"[0-9a-f]{64}", str(sha)) for sha in model_ids)
                and all(s["capture_complete"] for s in sessions)
                and sum(neural) > 0 and sum(delta) > 0
                and (_lower_bound(neural) or float("-inf")) > 0
                and (_lower_bound(delta) or float("-inf")) > 0)
    protocol_ok = True
    if protocol:
        today = review_as_of or datetime.now(ET).date()
        if isinstance(today, str):
            today = date.fromisoformat(today)
        protocol_ok = (today >= date.fromisoformat(protocol["review_date"]) and
                       model_ids == {protocol["model_sha256"]} and
                       min_sessions == protocol["minimum_complete_sessions"] and
                       min_entry_fills == protocol["minimum_exact_entry_fills"])
        eligible = eligible and protocol_ok
    return {"strategy": "neural_vs_frozen_orb", "sessions": sessions,
            "excluded_pre_protocol_sessions": len(all_dates) - len(dates),
            "protocol": ({"start_date": protocol["start_date"],
                          "review_date": protocol["review_date"],
                          "frozen_model_sha256": protocol["model_sha256"],
                          "review_and_model_match": protocol_ok,
                          "sha256": hashlib.sha256(json.dumps(protocol, sort_keys=True,
                              separators=(",", ":")).encode()).hexdigest()} if protocol else None),
            "paired_complete_sessions": len(complete), "candidate_sessions": len(sessions),
            "entry_fills": entry_fills, "model_sha256": sorted(str(x) for x in model_ids),
            "states": dict(counts), "totals_after_order_fees": {
                "baseline": round(sum(baseline), 2), "neural": round(sum(neural), 2),
                "paired_neural_minus_baseline": round(sum(delta), 2),
                "neural_lower_95pct_bootstrap": _lower_bound(neural),
                "paired_lower_95pct_bootstrap": _lower_bound(delta)},
            "promotion": "eligible" if eligible else "blocked",
            "requirements": {"complete_sessions": min_sessions,
                             "exact_entry_fills": min_entry_fills,
                             "conditions": "single valid frozen neural model; independent quote "
                             "capture complete for each opportunity; no unresolved results; "
                             "positive absolute neural after-fee P&L and paired delta; "
                             "positive session-bootstrap lower bounds"},
            "note": "Only exact-order fee-linked results count. Abstentions and unfilled "
                    "orders count as zero. Missing activities/fees block promotion. "
                    "Paper fills do not establish live profitability."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--capture-db", type=Path, default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--out", type=Path, default=Path("results/paired_paper_report.json"))
    parser.add_argument("--protocol", type=Path, default=Path("forward_protocol.json"))
    args = parser.parse_args(argv)
    protocol = json.loads(args.protocol.read_text(encoding="utf-8"))
    if (protocol.get("schema") != "dt11-forward-protocol-v1" or
            protocol.get("minimum_complete_sessions") != 60 or
            protocol.get("minimum_exact_entry_fills") != 100 or
            not re.fullmatch(r"[0-9a-f]{64}", protocol.get("model_sha256", "")) or
            date.fromisoformat(protocol["start_date"]) >= date.fromisoformat(protocol["review_date"])):
        raise ValueError("invalid frozen forward protocol")
    ledger = Ledger(args.db)
    try:
        State(ledger)
        rows = list(ledger.rows())
        cur = ledger.db.execute("SELECT client_order_id,candidate_id,phase,order_json "
                                "FROM paper_intents")
        intents = [{"cid": cid, "candidate": candidate, "phase": phase,
                    "order": json.loads(order) if order else None}
                   for cid, candidate, phase, order in cur]
        capture_coverage = {}
        capture_counts = {}
        if args.capture_db.exists():
            capture = Ledger(args.capture_db)
            try:
                try:
                    plan_rows = capture.db.execute("SELECT candidate_id,plan_json,created_at,finished_at "
                                                   "FROM option_capture_plans")
                    plans = [(cid, json.loads(p), created, finished)
                             for cid, p, created, finished in plan_rows]
                except Exception as exc:
                    if "no such table" not in str(exc):
                        raise
                    plans = []
                shadow = shadow_summarize(list(capture.rows()), plans)
                capture_counts = shadow["counts"]
                plan_by_id = {cid: p for cid, p, _, _ in plans}
                for session in shadow["sessions"]:
                    day = session["candidate_id"].split(":")[1]
                    marked = {r["symbol"] for r in session["contract_coverage"]
                              if r["state"] == "mark_derived_fee_unknown" and
                              r["exit_path_complete"]}
                    rights = {c["type"] for c in plan_by_id[session["candidate_id"]]["contracts"]
                              if c["symbol"] in marked}
                    capture_coverage[day] = (session["capture_state"] == "complete" and
                                             rights == {"call", "put"})
            finally:
                capture.close()
        report = compare(rows, intents, capture_coverage=capture_coverage, protocol=protocol)
        report["separate_evidence"] = {"mark_derived_contract_counts": capture_counts,
                                       "fill_backed_session_counts": report["states"],
                                       "note": "Mark-derived quotes are never added to broker P&L."}
    finally:
        ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("candidate_sessions", "paired_complete_sessions", "entry_fills",
                       "totals_after_order_fees", "promotion")}))


if __name__ == "__main__":
    main()
