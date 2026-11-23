"""Independent paper-service watchdog; use a timer to catch a stopped process."""
import argparse
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from forward_capture import load_paper_env
from paper_status import status


def check(db, state_file, *, now=None, send=None, prefix="paper", paired_db=None):
    now = now or datetime.now(timezone.utc)
    health = status(db, now=now, prefix=prefix)
    if prefix == "capture" and paired_db is not None:
        from capture_readiness import readiness
        health = readiness(paired_db, db, now=now)
        health["healthy"] = health["ready"]
    if health["healthy"]:
        return health
    last = None
    if state_file.exists():
        try:
            last = datetime.fromisoformat(json.loads(state_file.read_text())["sent_at"])
        except (KeyError, ValueError, OSError):
            pass
    if last and (now - last).total_seconds() < 300:
        return health
    message = "dt11 " + prefix + " service unhealthy: " + json.dumps(health, sort_keys=True)
    if send:
        send(message)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    temp = state_file.with_suffix(".tmp")
    temp.write_text(json.dumps({"sent_at": now.isoformat(), "health": health}) + "\n")
    temp.replace(state_file)
    return health


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--state", type=Path, default=Path("data/paper_watchdog_state.json"))
    parser.add_argument("--prefix", choices=("paper", "capture"), default="paper")
    parser.add_argument("--paper-db", type=Path,
                        help="for capture, alert when a paper breakout has no matching plan")
    args = parser.parse_args()
    load_paper_env()
    webhook = os.getenv("PAPER_ALERT_WEBHOOK_URL")
    if webhook and not webhook.startswith("https://"):
        raise ValueError("webhook must use HTTPS")

    def send(message):
        if not webhook:
            return
        request = urllib.request.Request(webhook, data=json.dumps({"text": message}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=8) as response:
            if response.status >= 300:
                raise RuntimeError(f"webhook HTTP {response.status}")

    health = check(args.db, args.state, send=send, prefix=args.prefix,
                   paired_db=args.paper_db)
    print(json.dumps(health), flush=True)
    raise SystemExit(0 if health["healthy"] else 1)


if __name__ == "__main__":
    main()
