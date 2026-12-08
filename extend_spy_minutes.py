"""GET-only fetch of SPY regular-session 1-minute bars after the frozen set.

The frozen research dataset data/spy_1min.csv ends on 2026-03-13 and must
never be overwritten. This writes the later sessions to a SEPARATE file in
the same minute-bar style so the session calendar used by signal research
and option acquisition can extend to the present. Only complete 390-minute
sessions are usable downstream (_read_sessions drops the rest, e.g. early
closes). Never places orders and never prints credentials.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fetch_premarket import fetch_bars
from forward_capture import load_paper_env
from nn_forecast import ET, _read_sessions

FROZEN = Path("data/spy_1min.csv")
FROZEN_END = "2026-03-13"


def rth_rows(bars):
    """Keep bars whose ET start is 09:30-15:59; emit frozen-CSV style rows."""
    rows = []
    for bar in bars:
        start = datetime.fromisoformat(str(bar["t"]).replace("Z", "+00:00"))
        local = start.astimezone(ET)
        minute = local.hour * 60 + local.minute
        if not 9 * 60 + 30 <= minute < 16 * 60:
            continue
        rows.append({"iminu": start.astimezone(timezone.utc)
                     .strftime("%Y%m%d%H%M%S"),
                     "popn": bar["o"], "phgh": bar["h"], "plow": bar["l"],
                     "pcls": bar["c"], "pvol": bar["v"]})
    return rows


def write_extension(rows, path):
    path = Path(path)
    if path.resolve() == FROZEN.resolve():
        raise ValueError("refusing to overwrite the frozen SPY dataset")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("iminu", "popn", "phgh",
                                                    "plow", "pcls", "pvol"))
        writer.writeheader()
        for row in sorted(rows, key=lambda r: r["iminu"]):
            writer.writerow(row)
    tmp.replace(path)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path,
                        default=Path(__file__).resolve().parent / ".env")
    parser.add_argument("--start", default="2026-03-16",
                        help="first session day after the frozen dataset")
    # SIP rejects windows touching the most recent minutes (403), so the
    # default ends yesterday; complete sessions are what matter downstream.
    parser.add_argument("--end", default=(datetime.now(timezone.utc)
                        - timedelta(days=1)).date().isoformat())
    parser.add_argument("--out", type=Path,
                        default=Path("data/spy_1min_extension.csv"))
    args = parser.parse_args(argv)
    if args.start <= FROZEN_END:
        parser.error(f"--start must be after the frozen dataset end "
                     f"{FROZEN_END}")
    load_paper_env(args.env_file)
    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    bars = fetch_bars(key, secret, feed="sip",
                      start=f"{args.start}T00:00:00Z",
                      end=f"{args.end}T23:59:59Z")
    rows = rth_rows(bars)
    path = write_extension(rows, args.out)
    complete = _read_sessions(path)
    print(json.dumps({"bars_fetched": len(bars), "rth_rows": len(rows),
                      "days": len({row["iminu"][:8] for row in rows}),
                      "complete_sessions": len(complete),
                      "first": min(complete, default=None),
                      "last": max(complete, default=None),
                      "out": str(path),
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                     indent=2))


if __name__ == "__main__":
    main()
