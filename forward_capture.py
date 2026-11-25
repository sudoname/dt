"""Read-only, append-only forward evidence capture for the 11-part lab.

No order submission or notification delivery. Every row preserves when this
process first observed it; a publication timestamp never substitutes for that.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

COMPONENTS = ("scanner", "news", "entry", "exit", "timemachine", "risk",
              "budget", "broker", "alerts", "analyst", "pelosi")
ET_ZONE = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent


def load_paper_env(path=ROOT / ".env"):
    """Read only allowlisted paper settings, without replacing process environment."""
    if not Path(path).exists():
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        allowed = {"ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ALPACA_PAPER_ENDPOINT",
                   "APCA_API_KEY_ID", "APCA_API_SECRET_KEY",
                   "PAPER_EXPECTED_ACCOUNT_ID", "PAPER_ORDERS_ENABLED", "PAPER_STOCK_FEED",
                   "PAPER_OPTION_FEED", "PAPER_MAX_QUOTE_AGE_SECONDS", "PAPER_POLL_SECONDS",
                   "PAPER_MAX_PREMIUM", "PAPER_MAX_DAILY_LOSS", "PAPER_MAX_SPREAD_RATIO",
                   "PAPER_ENTRY_BUFFER", "PAPER_ENTRY_ORDER_AGE_SECONDS", "PAPER_ALERT_WEBHOOK_URL"}
        allowed.update({"PAPER_OPTION_HARD_STOP_PCT", "PAPER_TRAIL_ACTIVATE_PCT",
                        "PAPER_TRAIL_PCT", "PAPER_TRAIL_TIGHTEN_AT_PCT",
                        "PAPER_TRAIL_TIGHT_PCT", "PAPER_TAKE_PROFIT_PCT",
                        "PAPER_NN_ENABLED", "PAPER_NN_MODEL", "CAPTURE_POLL_SECONDS",
                        "CAPTURE_MAX_QUOTE_AGE_SECONDS", "CAPTURE_STRIKES_PER_RIGHT",
                        "CAPTURE_EXPIRIES", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"})
        if key in allowed and value.strip():
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


def utc_now():
    return datetime.now(timezone.utc)


def stamp(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamps must have an explicit UTC offset")
    return dt.astimezone(timezone.utc).isoformat()


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS evidence ("
                        "event_id TEXT PRIMARY KEY, component TEXT NOT NULL, "
                        "kind TEXT NOT NULL, candidate_id TEXT, observed_at TEXT NOT NULL, "
                        "source_at TEXT, source TEXT NOT NULL, payload_json TEXT NOT NULL, "
                        "payload_sha256 TEXT NOT NULL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS evidence_by_candidate "
                        "ON evidence(candidate_id, observed_at)")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.db.commit()

    def lock_paper_account(self, account_id):
        if not isinstance(account_id, str) or not account_id:
            raise ValueError("paper account response has no account ID")
        prior = self.db.execute("SELECT value FROM meta WHERE key='paper_account_id'").fetchone()
        if prior and prior[0] != account_id:
            raise ValueError("paper account ID changed: use a new ledger for the new account")
        self.db.execute("INSERT OR IGNORE INTO meta VALUES ('paper_account_id', ?)",
                        (account_id,))
        self.db.commit()

    def close(self):
        self.db.close()

    def append(self, component, kind, payload, *, candidate_id=None,
               source="manual", source_at=None, observed_at=None, event_id=None):
        if component not in COMPONENTS or not isinstance(payload, dict):
            raise ValueError("known component and JSON object payload required")
        observed = stamp(observed_at or utc_now().isoformat())
        source_time = stamp(source_at) if source_at else None
        if source_time and source_time > observed:
            raise ValueError("source timestamp cannot be in the future")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                             allow_nan=False)
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        key = event_id or uuid.uuid4().hex
        cur = self.db.execute("INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?,?,?)",
                              (key, component, kind, candidate_id, observed,
                               source_time, source, encoded, digest))
        self.db.commit()
        return bool(cur.rowcount)

    def rows(self, *, component=None, candidate_id=None):
        sql = "SELECT event_id,component,kind,candidate_id,observed_at,source_at,source,payload_json FROM evidence WHERE 1=1"
        params = []
        if component:
            sql += " AND component=?"
            params.append(component)
        if candidate_id:
            sql += " AND candidate_id=?"
            params.append(candidate_id)
        sql += " ORDER BY observed_at,event_id"
        for row in self.db.execute(sql, params):
            yield dict(zip(("event_id", "component", "kind", "candidate_id",
                            "observed_at", "source_at", "source", "payload"),
                           (*row[:-1], json.loads(row[-1]))))


def http_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def http_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "day-trader-11-lab/1.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.read().decode("utf-8")


def collect_bars(ledger, symbols, *, now=None, fetch=http_json):
    now = now or utc_now()
    count = 0
    for symbol in symbols:
        url = ("https://query2.finance.yahoo.com/v8/finance/chart/" +
               urllib.parse.quote(symbol) + "?range=1d&interval=1m")
        result = fetch(url)["chart"]["result"][0]
        timestamps = result.get("timestamp") or []
        quote = result["indicators"]["quote"][0]
        for i, epoch in enumerate(timestamps):
            start = datetime.fromtimestamp(epoch, timezone.utc)
            local = start.astimezone(ET_ZONE)
            if not (datetime.min.time().replace(hour=9, minute=30) <= local.time() <
                    datetime.min.time().replace(hour=16)) or start + timedelta(minutes=1) > now:
                continue
            fields = {k: (quote.get(k) or [None] * len(timestamps))[i]
                      for k in ("open", "high", "low", "close", "volume")}
            if any(fields[k] is None for k in ("open", "high", "low", "close")):
                continue
            payload = {"symbol": symbol, "bar_start_utc": start.isoformat(), **fields,
                       "feed": "Yahoo unofficial 1-minute chart"}
            count += ledger.append("scanner", "market_bar", payload,
                                   candidate_id=f"{symbol}:{local.date()}", source="yahoo_chart",
                                   source_at=(start + timedelta(minutes=1)).isoformat(),
                                   observed_at=now.isoformat(), event_id=f"bar:{symbol}:{epoch}")
    return count


def collect_news(ledger, symbols, *, now=None, fetch=http_text):
    now = now or utc_now()
    count = 0
    for symbol in symbols:
        url = "https://feeds.finance.yahoo.com/rss/2.0/headline?" + urllib.parse.urlencode(
            {"s": symbol, "region": "US", "lang": "en-US"})
        root = ET.fromstring(fetch(url))
        for item in root.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            title = (item.findtext("title") or "").strip()
            if not link or not title:
                continue
            payload = {"symbol": symbol, "title": title, "url": link,
                       "published_text": item.findtext("pubDate"),
                       "first_seen_at": now.isoformat()}
            source_at = None
            if payload["published_text"]:
                try:
                    published = parsedate_to_datetime(payload["published_text"])
                    if published.tzinfo and published.astimezone(timezone.utc) <= now:
                        source_at = published.isoformat()
                except (TypeError, ValueError, IndexError):
                    pass
            count += ledger.append("news", "headline", payload,
                                   candidate_id=f"{symbol}:{now.astimezone(ET_ZONE).date()}",
                                   source="yahoo_rss", source_at=source_at,
                                   observed_at=now.isoformat(),
                                   event_id="news:" + hashlib.sha256(
                                       (symbol + link).encode()).hexdigest())
    return count


def collect_paper_activities(ledger, *, after=None, now=None, fetch=http_json):
    """Read paper-account activity pages only. Never call an order endpoint."""
    now = now or utc_now()
    load_paper_env()
    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise RuntimeError("paper Alpaca credentials unavailable")
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    account = fetch("https://paper-api.alpaca.markets/v2/account", headers)
    if not isinstance(account, dict):
        raise ValueError("invalid paper account response")
    ledger.lock_paper_account(account.get("id"))
    lower = stamp(after or (now - timedelta(days=7)).isoformat())
    token = None
    seen = set()
    count = 0
    for _ in range(100):
        query = {"activity_types": "FILL,FEE,OPEXP,OPASN", "direction": "asc",
                 "page_size": 100, "after": lower}
        if token:
            query["page_token"] = token
        url = "https://paper-api.alpaca.markets/v2/account/activities?" + urllib.parse.urlencode(query)
        rows = fetch(url, headers)
        if not isinstance(rows, list):
            raise ValueError("paper account activity response was not a list")
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            count += ledger.append("broker", "account_activity", row,
                                   source="alpaca_paper_activity", observed_at=now.isoformat(),
                                   source_at=row.get("transaction_time") or row.get("created_at"),
                                   event_id="paper_activity:" + str(row["id"]))
        if len(rows) < 100:
            return count
        next_token = rows[-1].get("id") if isinstance(rows[-1], dict) else None
        if not next_token or next_token in seen:
            raise RuntimeError("paper activity pagination stalled")
        seen.add(next_token)
        token = next_token
    raise RuntimeError("paper activity page limit reached")


def record_alert_conditions(ledger, *, now=None):
    """Record observed stop/target conditions; never claim delivery or fill."""
    now = now or utc_now()
    plans = [r for r in ledger.rows(component="exit") if r["kind"] == "plan"]
    bars = list(ledger.rows(component="scanner"))
    count = 0
    for plan in plans:
        p = plan["payload"]
        cid = plan["candidate_id"]
        if not cid or not all(k in p for k in ("symbol", "stop", "target")):
            continue
        relevant = [b for b in bars if b["kind"] == "market_bar" and
                    b["candidate_id"] == cid and
                    stamp(b["payload"].get("bar_start_utc")) >= plan["observed_at"] and
                    b["payload"].get("symbol") == p["symbol"]]
        for bar in relevant:
            b = bar["payload"]
            if b["low"] <= float(p["stop"]):
                condition = "stop_touched"
            elif b["high"] >= float(p["target"]):
                condition = "target_touched"
            else:
                continue
            count += ledger.append("alerts", "condition_observed",
                                   {"condition": condition, "bar_event_id": bar["event_id"],
                                    "delivery": "not_sent", "broker_fill": "unknown"},
                                   candidate_id=cid, source="local_bar_check",
                                   observed_at=now.isoformat(),
                                   event_id=f"alert:{cid}:{condition}")
            break
    return count


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    sub = ap.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="archive one JSON output from any of the 11 components")
    rec.add_argument("--component", required=True, choices=COMPONENTS)
    rec.add_argument("--kind", required=True)
    rec.add_argument("--candidate-id")
    rec.add_argument("--source", required=True)
    rec.add_argument("--source-at")
    rec.add_argument("--file", type=Path, required=True)
    rec.add_argument("--event-id", help="stable external ID for duplicate-safe imports")
    public = sub.add_parser("poll-public", help="archive completed SPY/stock bars and first-seen news")
    public.add_argument("--symbols", default="SPY")
    paper = sub.add_parser("poll-paper", help="read Alpaca paper activity, no orders")
    paper.add_argument("--after", help="UTC backfill lower bound; defaults to seven days")
    sub.add_parser("check-alerts", help="archive stop/target observations without sending alerts")
    sub.add_parser("status")
    args = ap.parse_args(argv)
    ledger = Ledger(args.db)
    try:
        if args.command == "record":
            payload = json.loads(args.file.read_text(encoding="utf-8"))
            result = {"inserted": int(ledger.append(args.component, args.kind, payload,
                candidate_id=args.candidate_id, source=args.source,
                source_at=args.source_at, event_id=args.event_id))}
        elif args.command == "poll-public":
            symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
            result = {"bars": collect_bars(ledger, symbols),
                      "headlines": collect_news(ledger, symbols)}
        elif args.command == "poll-paper":
            result = {"paper_activities": collect_paper_activities(ledger, after=args.after)}
        elif args.command == "check-alerts":
            result = {"observed_conditions": record_alert_conditions(ledger)}
        else:
            result = {"counts": {c: sum(1 for _ in ledger.rows(component=c))
                                 for c in COMPONENTS}}
        print(json.dumps(result, indent=2))
    finally:
        ledger.close()


if __name__ == "__main__":
    main()
