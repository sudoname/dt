"""Read-only, resumable Alpaca SIP quote collection for the registered ORB trades."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from fetch_premarket import DATA, _get
from forward_capture import load_paper_env
from spy_orb import ET

ROOT = Path(__file__).resolve().parent
PROTOCOL = ROOT / "studies/orb_relative_volume_protocol.json"
BASELINE = ROOT / "results/research/multi_symbol_orb.json"
DEFAULT_OUT = ROOT / "archives/rvol_sip_quotes.json"
NANO = 1_000_000_000


def fingerprints():
    return {k: hashlib.sha256(p.read_bytes()).hexdigest()
            for k, p in (("baseline_sha256", BASELINE), ("protocol_sha256", PROTOCOL))}


def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(obj, allow_nan=False, separators=(",", ":")) + "\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def boundary(day, clock):
    return datetime.fromisoformat(day + "T" + clock).replace(tzinfo=ET).astimezone(timezone.utc)


def nanos(stamp):
    # datetime alone discards the last three decimal places and could use a future quote.
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z", stamp)
    if not match:
        raise ValueError("invalid SIP UTC quote timestamp")
    whole = datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc)
    return int(whole.timestamp()) * NANO + int((match[2] or "").ljust(9, "0"))


def regular(q):
    return (q.get("c") in (["R"], ["R", "R"]) and
            all(isinstance(q.get(k), (float, int)) and math.isfinite(q[k]) for k in ("bp", "ap")) and
            0 < q["bp"] <= q["ap"] and all(type(q.get(k)) is int and q[k] > 0 for k in ("bs", "as")))


def sizes(q, day):
    # Alpaca's historical stock quotes use 100-share lots for the seven names
    # before 2025-11-03, and share counts from the SIP reporting change onward.
    lot = 100 if day < "2025-11-03" else 1
    return q["bs"] * lot, q["as"] * lot


def fetch(symbol, start, end, headers, transport=None, pause=time.sleep):
    def utc(dt):
        return dt.isoformat().replace("+00:00", "Z")
    params = dict(symbols=symbol, start=utc(start), end=utc(end), limit=10000,
                  feed="sip", asof="-", sort="asc")
    result, tokens = [], set()
    while True:
        url = DATA + "/v2/stocks/quotes?" + urlencode(params)
        for attempt in range(5):
            pause(.31)
            try:
                payload = _get(url, headers, transport)
                break
            except (HTTPError, URLError, TimeoutError) as exc:
                if isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                    raise
                if attempt == 4:
                    raise
                retry = exc.headers.get("Retry-After", "") if isinstance(exc, HTTPError) and exc.headers else ""
                pause(max(2 ** attempt, int(retry) if retry.isdigit() else 0))
        page = payload["quotes"] or {}
        if set(page) - {symbol}:
            raise ValueError("unexpected quote symbol")
        result.extend(page.get(symbol, []))
        token = payload.get("next_page_token")
        if not token:
            return result
        if token in tokens:
            raise ValueError("repeated SIP page token")
        tokens.add(token)
        params["page_token"] = token


def pick(quotes, at, age, trade=None):
    start = int(at.timestamp()) * NANO
    intraminute = trade is not None and trade["outcome"] != "flat"
    prevailing = None
    previous = -1
    def usable(q):
        if q is None or not regular(q):
            return False
        if not intraminute:
            return True
        return q["bp"] <= trade["stop"] if trade["outcome"] == "stop" else q["bp"] >= trade["target"]
    for q in quotes:
        ts = nanos(q["t"])
        if ts < previous:
            raise ValueError("out-of-order SIP quote")
        previous = ts
        if ts <= start:
            if ts >= start - age * NANO:
                prevailing = q
            continue
        if usable(prevailing):
            return prevailing
        if not intraminute or ts >= start + 60 * NANO:
            return None
        if usable(q):
            return q
    return prevailing if usable(prevailing) else None


def collect_trade(symbol, t, age, headers):
    entry = boundary(t["date"], t["entry_at_et"])
    exit_at = boundary(t["date"], t["exit_at_et"])
    def window(at, end):
        return fetch(symbol, at - timedelta(seconds=age), end, headers)
    end = exit_at if t["outcome"] == "flat" else exit_at + timedelta(minutes=1)
    departures = window(exit_at, end)
    arrivals = departures if entry == exit_at else window(entry, entry)
    return {"entry": pick(arrivals, entry, age), "exit": pick(departures, exit_at, age, t)}


def projection(evidence, t, fee, age):
    """Frozen-minute quote marks, not broker fills. An unknown open exit is never free."""
    if evidence is None:
        return "missing_entry_quote", None
    entry = evidence["entry"]
    exit_q = evidence["exit"]
    day = t["date"]
    if entry is not None and pick([entry], boundary(day, t["entry_at_et"]), age) != entry:
        raise ValueError("invalid entry quote in evidence")
    if exit_q is not None and pick([exit_q], boundary(day, t["exit_at_et"]), age, t) != exit_q:
        raise ValueError("invalid exit quote in evidence")
    if entry is None:
        return "missing_entry_quote", None
    if sizes(entry, day)[1] < t["shares"]:
        return "missed_entry_depth", 0.
    if exit_q is None:
        return "unresolved_exit_quote_or_trigger", None
    if sizes(exit_q, day)[0] < t["shares"]:
        return "unresolved_exit_depth", None
    return "quote_marked", t["shares"] * (exit_q["bp"] - entry["ap"]) - 2 * fee


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--env-file", type=Path, default=ROOT / ".env")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    load_paper_env(args.env_file)
    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    if not key or not secret:
        ap.exit(2, "No Alpaca credentials available on this host.\n")
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Accept": "application/json"}
    identity = fingerprints()
    archive = {"feed": "sip", **identity, "quotes": {}}
    cache = args.out.parent / (args.out.name + ".parts") / (identity["protocol_sha256"] + identity["baseline_sha256"])
    baseline = json.loads(BASELINE.read_text())
    age = json.loads(PROTOCOL.read_text())["max_quote_age_seconds"]
    for symbol, sleeve in baseline["per_symbol"].items():
        for t in sleeve["trades"]:
            trade_id = symbol + "_" + t["date"]
            path = cache / (trade_id + ".json")
            if path.is_file():
                evidence = json.loads(path.read_text())
            else:
                evidence = collect_trade(symbol, t, age, headers)
                atomic_json(path, evidence)
            projection(evidence, t, 0, age)
            archive["quotes"][trade_id] = evidence
        print(f"{symbol}: {len(sleeve['trades'])} completed windows", file=sys.stderr, flush=True)
    atomic_json(args.out, archive)
    print(args.out.resolve())


if __name__ == "__main__":
    main()
