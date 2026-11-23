"""Read-only local health probe for the paper process (exit code 1 if unhealthy)."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from forward_capture import stamp


def status(path, *, now=None, max_age=90, prefix="paper"):
    now = now or datetime.now(timezone.utc)
    if prefix not in {"paper", "capture"}:
        raise ValueError("unknown service health prefix")
    if not path.is_file():
        return {"healthy": False, "reason": "ledger_missing"}
    db = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        values = dict(db.execute("SELECT key,value FROM meta WHERE key IN (?,?)",
                                 (prefix + "_heartbeat", prefix + "_health")))
    finally:
        db.close()
    heartbeat = values.get(prefix + "_heartbeat")
    health = values.get(prefix + "_health")
    if not heartbeat:
        return {"healthy": False, "reason": "heartbeat_missing", "last_state": health}
    age = (now - datetime.fromisoformat(stamp(heartbeat))).total_seconds()
    failure_states = {"signal_unavailable", "universe_unavailable",
                      "option_snapshot_unavailable", "capture_incomplete"}
    return {"healthy": 0 <= age <= max_age and bool(health) and
            not health.startswith("error:") and health not in failure_states,
            "age_seconds": round(age, 1), "last_state": health, "last_heartbeat": heartbeat}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--max-age", type=int, default=90)
    parser.add_argument("--prefix", choices=("paper", "capture"), default="paper")
    args = parser.parse_args()
    result = status(args.db, max_age=args.max_age, prefix=args.prefix)
    print(json.dumps(result))
    raise SystemExit(0 if result["healthy"] else 1)


if __name__ == "__main__":
    main()
