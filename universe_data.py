"""Inventory per-symbol minute files and compute point-in-time ORB membership."""
import argparse
from collections import deque
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from statistics import median

from spy_orb import ET, read_days

DIRECTORY = Path("data/universe")
PROTOCOL = Path("studies/multi_symbol_protocol.json")
COLUMNS = ("popn", "phgh", "plow", "pcls", "pvol")


def canonical_number(raw):
    value = Decimal(raw)
    if not value.is_finite():
        raise ValueError("nonfinite OHLCV value")
    return format(value.normalize(), "f") if value else "0"


def inventory(path, source, adjustment):
    digest = hashlib.sha256()
    count = 0
    first = last = None
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            stamp = row["iminu"]
            record = [stamp, *(canonical_number(row[k]) for k in COLUMNS)]
            digest.update((",".join(record) + "\n").encode("ascii"))
            first = stamp if first is None else min(first, stamp)
            last = stamp if last is None else max(last, stamp)
            count += 1
    if not count:
        raise ValueError(f"empty input: {path}")
    return {"source": source, "adjustment": adjustment, "first_bar_utc": first,
            "last_bar_utc": last, "row_count": count, "parsed_sha256": digest.hexdigest()}


def build_manifest(directory, provenance):
    files = {p.name[:-9]: p for p in directory.glob("*_1min.csv")}
    if files.keys() != provenance.keys() or "SPY" not in files:
        raise ValueError("provide source and adjustment metadata for every CSV, including SPY")
    policies = set()
    entries = {}
    for symbol, path in sorted(files.items()):
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]*", symbol):
            raise ValueError("invalid symbol filename")
        source, adjustment = (provenance[symbol][k].strip() for k in ("source", "adjustment"))
        if not source or not adjustment:
            raise ValueError("source and adjustment required")
        policies.add(adjustment)
        entries[symbol] = inventory(path, source, adjustment)
    if len(policies) != 1 or (len(files) > 1 and any(
            w in next(iter(policies)).lower() for w in ("unknown", "unverified", "unspecified"))):
        raise ValueError("multiple symbols require one documented uniform adjustment policy")
    return {"schema": 1, "hash_format": "SHA-256 over UTC iminu,open,high,low,close,volume; canonical decimal CSV rows and LF",
            "adjustment": next(iter(policies)), "symbols": entries}


def daily_metrics(path):
    days, _ = read_days(path, with_volume=True)
    return {d: (sum(b[3] * b[4] for b in bars), bars[-1][3]) for d, bars in days.items()}


def membership(calendar, metrics, first_dates, protocol):
    """Decide before inserting today's observation; absent dates age out naturally."""
    members = {d: [] for d in calendar}
    tradable = {s: set() for s in metrics}
    for symbol, daily in sorted(metrics.items()):
        trailing = deque(maxlen=protocol["lookback"])
        for day in calendar:
            if day < first_dates[symbol]:
                continue
            prior = [v for v in trailing if v is not None]
            if (len(trailing) == protocol["lookback"] and len(prior) >= protocol["minimum_complete"]
                    and median(v[0] for v in prior) >= protocol["minimum_median_dollar_volume"]
                    and median(v[1] for v in prior) >= protocol["minimum_median_close"]):
                members[day].append(symbol)
                if day in daily:
                    tradable[symbol].add(day)
            trailing.append(daily.get(day))
    return members, tradable


def first_date(entry):
    stamp = datetime.strptime(entry["first_bar_utc"], "%Y%m%d%H%M%S")
    return stamp.replace(tzinfo=timezone.utc).astimezone(ET).date().isoformat()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DIRECTORY)
    parser.add_argument("--provenance", type=Path, required=True,
                        help="JSON object keyed by symbol with source and adjustment strings")
    args = parser.parse_args()
    manifest = build_manifest(args.directory, json.loads(args.provenance.read_text()))
    (args.directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
