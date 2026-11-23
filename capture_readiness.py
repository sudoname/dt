"""Read-only startup and same-opportunity coverage check for two paper processes."""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from option_shadow import summarize
from paper_status import status


def _rows(db, sql):
    if not db.is_file():
        return []
    connection = sqlite3.connect(f"file:{db.resolve()}?mode=ro", uri=True)
    try:
        return connection.execute(sql).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise
    finally:
        connection.close()


def readiness(paper_db, capture_db, *, now=None, start_date=None):
    now = now or datetime.now(timezone.utc)
    start_date = start_date or json.loads(Path(__file__).with_name(
        "forward_protocol.json").read_text(encoding="utf-8"))["start_date"]
    paper = status(paper_db, now=now)
    capture = status(capture_db, now=now, prefix="capture")
    paper_candidates = {cid for (cid,) in _rows(paper_db,
        "SELECT DISTINCT candidate_id FROM evidence WHERE component='entry' "
        "AND kind='candidate' AND candidate_id LIKE 'SPY:%:orb'")
        if cid and len(cid.split(":")) == 3 and cid.split(":")[1] >= start_date}
    plans = {cid: (json.loads(plan), created, finished) for cid, plan, created, finished in
             _rows(capture_db, "SELECT candidate_id,plan_json,created_at,finished_at "
             "FROM option_capture_plans") if cid.split(":")[1] >= start_date}
    # Pending same-day plans are expected; finished sessions require both
    # rights and a continuous quote path for the full forecast hour.
    complete = set()
    recent = sorted(plans)[-5:]
    if recent:
        connection = sqlite3.connect(f"file:{capture_db.resolve()}?mode=ro", uri=True)
        try:
            events = [{"component": c, "kind": k, "candidate_id": cid, "observed_at": at,
                       "payload": json.loads(p)} for c, k, cid, at, p in connection.execute(
                       "SELECT component,kind,candidate_id,observed_at,payload_json FROM evidence "
                       "WHERE candidate_id IN (" + ",".join("?" for _ in recent) + ")",
                       recent)]
        finally:
            connection.close()
        report = summarize(events, [(cid, *plans[cid]) for cid in recent])
        for session in report["sessions"]:
            if (session["capture_state"] == "complete" and
                    {c["type"] for c in plans[session["candidate_id"]][0]["contracts"]
                     if any(x["symbol"] == c["symbol"] and x["horizon_complete"]
                            and x["exit_path_complete"]
                            for x in session["contract_coverage"])} == {"call", "put"}):
                complete.add(session["candidate_id"])
    missing = sorted(paper_candidates - plans.keys())
    incomplete = sorted(cid for cid in paper_candidates & set(recent)
                        if plans[cid][2] and cid not in complete)
    return {"ready": paper["healthy"] and capture["healthy"] and
                     not missing and not incomplete,
            "paper": paper, "capture": capture,
            "baseline_candidate_sessions": len(paper_candidates),
            "protocol_start_date": start_date,
            "capture_plans": len(plans), "recent_complete_quote_sessions": len(complete),
            "paper_candidates_missing_capture": missing,
            "finished_sessions_incomplete": incomplete,
            "note": "No candidate before a first breakout is normal. Check daily through "
                    "the 15:45 ET exit boundary; a live broker outcome still needs exact fills."}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--paper-db", type=Path, default=Path("data/forward_evidence.sqlite"))
    p.add_argument("--capture-db", type=Path, default=Path("data/option_evidence.sqlite"))
    args = p.parse_args(argv)
    result = readiness(args.paper_db, args.capture_db)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ready"] else 1)


if __name__ == "__main__":
    main()
