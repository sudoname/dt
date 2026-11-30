"""One-off GET-only fetch of historical SPY pre-market 1-minute bars.

Research data only: downloads extended-hours bars from the Alpaca data API,
keeps 04:00-09:29 ET, and writes a frozen CSV next to data/spy_1min.csv.
Never places orders and never prints credentials.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from forward_capture import load_paper_env

DATA = "https://data.alpaca.markets"
ET = ZoneInfo("America/New_York")
MAX_PAGES = 300


class FeedUnavailable(RuntimeError):
    """The account's data subscription does not serve the requested feed."""


def _get(url, headers, transport):
    if transport:
        return transport(url)
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=12) as response:
        return json.load(response)


def fetch_bars(key, secret, *, start, end, feed, symbol="SPY", asof=None,
               transport=None, pause=0.25):
    if not key or not secret:
        raise ValueError("Alpaca key and secret required for market data")
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
               "Accept": "application/json"}
    bars = []
    page_token = None
    for _ in range(MAX_PAGES):
        params = {"symbols": symbol, "timeframe": "1Min", "start": start,
                  "end": end, "adjustment": "raw", "sort": "asc",
                  "feed": feed, "limit": 10000}
        if asof is not None:
            params["asof"] = asof
        if page_token:
            params["page_token"] = page_token
        url = DATA + "/v2/stocks/bars?" + urllib.parse.urlencode(params)
        try:
            payload = _get(url, headers, transport)
        except urllib.error.HTTPError as error:
            if error.code == 403:
                raise FeedUnavailable(f"feed {feed} rejected (HTTP 403)")
            raise
        page = payload["bars"] or {}
        if set(page) - {symbol}:
            raise ValueError(f"unexpected symbol in {symbol} bars response")
        bars.extend(page.get(symbol, []))
        page_token = payload.get("next_page_token")
        if not page_token:
            return bars
        if pause:
            time.sleep(pause)
    raise RuntimeError("pagination did not terminate within the page cap")


def premarket_rows(bars):
    """Keep bars whose ET start is 04:00-09:29; emit frozen-CSV style rows."""
    rows = []
    for bar in bars:
        start = datetime.fromisoformat(str(bar["t"]).replace("Z", "+00:00"))
        local = start.astimezone(ET)
        minute = local.hour * 60 + local.minute
        if not 4 * 60 <= minute < 9 * 60 + 30:
            continue
        rows.append({"iminu": start.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S"),
                     "popn": bar["o"], "phgh": bar["h"], "plow": bar["l"],
                     "pcls": bar["c"], "pvol": bar["v"]})
    return rows


def write_csv(rows, path):
    path = Path(path)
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
    parser.add_argument("--start", default="2024-03-11")
    parser.add_argument("--end", default="2026-03-14")
    parser.add_argument("--feed", default="sip", choices=("sip", "iex"))
    parser.add_argument("--out", type=Path,
                        default=Path("data/spy_premarket_1min.csv"))
    args = parser.parse_args(argv)
    load_paper_env()
    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    start = f"{args.start}T00:00:00Z"
    end = f"{args.end}T00:00:00Z"
    feed = args.feed
    try:
        bars = fetch_bars(key, secret, start=start, end=end, feed=feed)
    except FeedUnavailable:
        if args.feed != "sip":
            raise
        feed = "iex"
        bars = fetch_bars(key, secret, start=start, end=end, feed=feed)
    rows = premarket_rows(bars)
    path = write_csv(rows, args.out)
    print(json.dumps({"feed": feed, "bars_fetched": len(bars),
                      "premarket_rows": len(rows),
                      "days": len({row["iminu"][:8] for row in rows}),
                      "out": str(path),
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                     indent=2))


if __name__ == "__main__":
    main()
