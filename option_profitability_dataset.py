"""Private offline dataset builder from existing capture plans and events."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from datetime import datetime
from option_replay import replay
from option_profitability_research import stamp

def build(plans, events, max_premium=2000.0, poll_seconds=60.0):
    by_id = defaultdict(list)
    for event in events:
        by_id[event["candidate_id"]].append(event)
    rows = []
    for cid, plan, created, finished in plans:
        if not finished:
            continue
        end = plan.get("exit_capture_until", plan["deadline"])
        ticks = by_id[cid]
        candidates = []
        for contract in plan["contracts"]:
            symbol = contract["symbol"]
            eligible = sorted((e for e in ticks if e["kind"] == "option_chain_quote"
                and e["payload"]["contract"]["symbol"] == symbol
                and e["payload"].get("quality") == "fresh"
                and stamp(created) <= stamp(e["observed_at"]) <= stamp(end)),
                key=lambda e: stamp(e["observed_at"]))
            if not eligible:
                continue
            first = eligible[0]
            at = first["observed_at"]
            snapshot = first["payload"].get("snapshot") or {}
            q = snapshot.get("latestQuote") or {}
            g = snapshot.get("greeks") or {}
            try:
                bid, ask = float(q["bp"]), float(q["ap"])
                features = [bid, ask, (ask-bid)/ask, float(g["delta"]),
                    float(g["gamma"]), float(g["theta"]), float(snapshot["impliedVolatility"])]
                import math
                if not all(math.isfinite(x) for x in features) or not 0 < bid <= ask:
                    continue
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
            candidates.append((at, symbol, features))
        if not candidates:
            continue
        # A common decision clock: only simultaneous observed snapshots qualify.
        at = min((c[0] for c in candidates), key=stamp)
        candidates = [c for c in candidates if stamp(c[0]) == stamp(at)]
        # Baseline is an explicit delta-nearest reference, NOT the frozen ORB.
        baseline = min(candidates, key=lambda c: (abs(abs(c[2][3])-.5), c[1]))[1]
        for _, symbol, features in candidates:
            # poll_seconds must match the capture cadence: the live service is
            # cron-driven once a minute, so replay's default 15s assumption
            # (35s gap tolerance) marks every real 60s inter-tick gap as an
            # entry_path_gap and zeroes out the whole dataset.
            result = replay(ticks, symbol, created_at=at, exit_until=end,
                strategy="baseline", max_premium=max_premium,
                poll_seconds=poll_seconds)
            # abstain (entry screen blocked) is a decision outcome worth $0, not a
            # capture gap; conflating it with unresolved hides the root cause and
            # blocks completeness on data that is in fact fully observed.
            state = {"mark_derived_assumed_cost":"filled", "missed_limit":"missed_fill",
                "abstain":"abstain"}.get(result["state"], "unresolved")
            rows.append({"opportunity_id":cid, "contract":symbol, "decision_at":at,
                "feature_at":at, "outcome_at":end, "features":features,
                "baseline":symbol == baseline, "state":state,
                "reason":result.get("reason") or result.get("exit_reason"),
                "net_usd":result.get("modeled_after_assumed_cost_dollars")})
    return rows

def main():
    from forward_capture import Ledger
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--max-premium", type=float, default=2000.0,
        help="per-contract premium cap in dollars; default matches the live "
             "paper service PAPER_MAX_PREMIUM so simulated eligibility mirrors "
             "what the deployed service is permitted to trade")
    p.add_argument("--poll-seconds", type=float, default=60.0,
        help="capture polling cadence in seconds; default matches the "
             "cron-driven once-a-minute live capture service")
    a = p.parse_args()
    if not a.db.is_file():
        p.error("capture database missing")
    ledger = Ledger(a.db)
    try:
        plans = [(cid,json.loads(blob),created,finished) for cid,blob,created,finished in
            ledger.db.execute("SELECT candidate_id,plan_json,created_at,finished_at FROM option_capture_plans")]
        rows = build(plans, list(ledger.rows()), max_premium=a.max_premium,
            poll_seconds=a.poll_seconds)
    finally:
        ledger.close()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rows, indent=2))
    print(json.dumps({"rows":len(rows), "evidence":"simulated quote outcomes only"}))

if __name__ == "__main__":
    main()
