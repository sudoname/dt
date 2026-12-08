"""Resumable GET-only acquisition of historical SPY option bars and trades.

For every complete session with a first-breakout ORB signal, this fetches
Alpaca historical 1-minute option bars (full regular session) and tick trades
(a short window after the signal) for the same frozen contract universe rule
the live capture service uses: up to two nearest expiries within the next
seven calendar days and the three nearest strikes per right around the
signal-time spot. Expired contracts are absent from /v2/options/contracts,
so OCC symbols are constructed directly from the session calendar and an
integer SPY strike grid; a constructed contract that never traded simply
returns no bars and is recorded as observed-empty, never fabricated.

Entitlement facts this module relies on (verified by live probes): historical
option 1-minute bars and option tick trades are served; option NBBO quote
history is NOT (404), and OPRA is not signed (403). Trade prints are
execution evidence only under explicitly assumed costs; they are not quotes.

Checkpointing: one task per session day recorded in <out>/state.json,
rewritten atomically after every task, so an interrupted run resumes by
skipping finished days. Never places orders and never prints credentials.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from nn_forecast import ET, _read_sessions

DATA = "https://data.alpaca.markets"
MAX_PAGES = 300
BAR_FIELDS = ("symbol", "t", "o", "h", "l", "c", "v", "n", "vw")
TRADE_FIELDS = ("symbol", "t", "p", "s", "x", "c")
# Mirrors the live capture defaults (CAPTURE_STRIKES_PER_RIGHT=3,
# CAPTURE_EXPIRIES=2) and select_universe's day+1..day+7 expiry window.
STRIKES_PER_RIGHT = 3
EXPIRIES = 2
EXPIRY_WINDOW_DAYS = 7


def occ_symbol(expiry, right, strike):
    """OCC symbol for an SPY contract; strike in dollars on the $1 grid."""
    code = int(round(strike * 1000))
    if not math.isclose(code, strike * 1000, abs_tol=1e-6):
        raise ValueError(f"strike {strike} is not millidollar-exact")
    return f"SPY{expiry:%y%m%d}{right}{code:08d}"


def breakout_signal(bars):
    """First-breakout detection, verbatim from breakout_benchmark.samples.

    Returns (bar_index, spot, direction) for the first 5-minute-spaced close
    outside the first-15-minute range between 09:50 and 11:00 ET, else None.
    """
    high = max(b["h"] for b in bars[:15])
    low = min(b["l"] for b in bars[:15])
    end = next((i for i in range(19, 90, 5)
                if bars[i]["c"] > high or bars[i]["c"] < low), None)
    if end is None:
        return None
    spot = bars[end]["c"]
    return end, spot, "call" if spot > high else "put"


def plan_day(day, bars, calendar, *, strikes_per_right=STRIKES_PER_RIGHT,
             expiries=EXPIRIES):
    """Frozen contract plan for one session, or None without a signal.

    calendar is the sorted list of session dates (ISO strings); SPY has
    listed daily expiries across the covered range, so the nearest expiries
    are the next sessions inside select_universe's day+1..day+7 window.
    """
    signal = breakout_signal(bars)
    if signal is None:
        return None
    end, spot, direction = signal
    anchor = date.fromisoformat(day)
    horizon = (anchor + timedelta(days=EXPIRY_WINDOW_DAYS)).isoformat()
    ahead = [d for d in calendar if day < d <= horizon][:expiries]
    if len(ahead) < expiries:
        return None  # calendar edge: refuse to guess unlisted expiries
    grid = sorted(range(int(spot) - 5, int(spot) + 7),
                  key=lambda s: (abs(s - spot), s))[:strikes_per_right]
    contracts = [occ_symbol(date.fromisoformat(e), r, s)
                 for e in ahead for r in ("C", "P") for s in sorted(grid)]
    # The signal is the CLOSE of bar `end`, known one minute after it opens.
    signal_at = datetime(anchor.year, anchor.month, anchor.day, 9, 30,
                         tzinfo=ET) + timedelta(minutes=end + 1)
    session_open = datetime(anchor.year, anchor.month, anchor.day, 9, 30,
                            tzinfo=ET)
    return {"day": day, "signal_at": signal_at.astimezone(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
            "session_open_utc": session_open.astimezone(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
            "session_close_utc": (session_open + timedelta(minutes=390))
            .astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "spot": spot, "direction": direction, "expiries": ahead,
            "strikes": sorted(grid), "contracts": contracts}


def _get(url, headers, transport):
    if transport:
        return transport(url)
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def fetch_option_series(key, secret, kind, symbols, *, start, end,
                        transport=None, pause=0.25, sleep=time.sleep):
    """Paginated fetch of option `bars` or `trades`, merged per symbol.

    Retries 429/5xx with exponential backoff honoring Retry-After, exactly
    like fetch_sip_basket.download_month; anything else raises immediately.
    """
    if not key or not secret:
        raise ValueError("Alpaca key and secret required for market data")
    if kind not in ("bars", "trades"):
        raise ValueError("kind must be bars or trades")
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
               "Accept": "application/json"}
    merged = {s: [] for s in symbols}
    page_token = None
    for _ in range(MAX_PAGES):
        params = {"symbols": ",".join(symbols), "start": start, "end": end,
                  "limit": 10000, "sort": "asc"}
        if kind == "bars":
            params["timeframe"] = "1Min"
        if page_token:
            params["page_token"] = page_token
        url = (DATA + f"/v1beta1/options/{kind}?" +
               urllib.parse.urlencode(params))
        for attempt in range(5):
            try:
                payload = _get(url, headers, transport)
                break
            except (urllib.error.HTTPError, urllib.error.URLError,
                    TimeoutError) as exc:
                code = getattr(exc, "code", None)
                if code not in {429, 500, 502, 503, 504} or attempt == 4:
                    raise
                delay = 2 ** attempt
                retry = (exc.headers.get("Retry-After", "")
                         if getattr(exc, "headers", None) else "")
                if retry.isdigit():
                    delay = max(delay, int(retry))
                sleep(delay)
        page = payload.get(kind) or {}
        if set(page) - set(symbols):
            raise ValueError(f"unexpected symbol in options {kind} response")
        for symbol, rows in page.items():
            merged[symbol].extend(rows)
        page_token = payload.get("next_page_token")
        if not page_token:
            return merged
        if pause:
            sleep(pause)
    raise RuntimeError("pagination did not terminate within the page cap")


def _write_csv(path, fields, rows):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(fields)
        for row in rows:
            writer.writerow(row)
    tmp.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _bar_rows(merged):
    for symbol in sorted(merged):
        prior = ""
        for b in merged[symbol]:
            if b["t"] <= prior:
                raise ValueError(f"unordered or duplicate bar for {symbol}")
            prior = b["t"]
            o, h, l, c, v = (b[k] for k in ("o", "h", "l", "c", "v"))
            if not (all(math.isfinite(x) for x in (o, h, l, c, v)) and
                    0 < l <= min(o, c) and max(o, c) <= h and v >= 0):
                raise ValueError(f"invalid option OHLCV for {symbol} at {b['t']}")
            yield (symbol, b["t"], o, h, l, c, v,
                   b.get("n", ""), b.get("vw", ""))


def _trade_rows(merged):
    for symbol in sorted(merged):
        for t in merged[symbol]:
            p, s = t["p"], t["s"]
            if not (math.isfinite(p) and p > 0 and s > 0):
                raise ValueError(f"invalid trade for {symbol} at {t['t']}")
            yield (symbol, t["t"], p, s, t.get("x", ""),
                   json.dumps(t.get("c", []), separators=(",", ":")))


def _load_state(out):
    path = out / "state.json"
    if path.is_file():
        state = json.loads(path.read_text())
        if state.get("schema") != 1:
            raise ValueError("unknown state schema")
        return state
    return {"schema": 1,
            "evidence": "historical option trade prints and bars; no NBBO "
                        "quote history is available on this entitlement",
            "tasks": {}}


def _save_state(out, state):
    tmp = out / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    tmp.replace(out / "state.json")


def acquire(csv_path, out, key, secret, *, start=None, end=None,
            max_days=None, trades_seconds=120, transport=None, pause=0.25,
            sleep=time.sleep, log=print):
    sessions = _read_sessions(csv_path)
    calendar = sorted(sessions)
    out.mkdir(parents=True, exist_ok=True)
    state = _load_state(out)
    done = fetched = 0
    for day in calendar:
        if (start and day < start) or (end and day > end):
            continue
        if max_days is not None and fetched >= max_days:
            break
        task = state["tasks"].get(day)
        if task and task["status"] in ("done", "no_signal", "calendar_edge"):
            done += 1
            continue
        plan = plan_day(day, sessions[day], calendar)
        if plan is None:
            status = ("no_signal" if breakout_signal(sessions[day]) is None
                      else "calendar_edge")
            state["tasks"][day] = {"status": status}
            _save_state(out, state)
            continue
        day_dir = out / "options" / day
        day_dir.mkdir(parents=True, exist_ok=True)
        bars = fetch_option_series(key, secret, "bars", plan["contracts"],
                                   start=plan["session_open_utc"],
                                   end=plan["session_close_utc"],
                                   transport=transport, pause=pause,
                                   sleep=sleep)
        files = {"bars.csv": _write_csv(day_dir / "bars.csv", BAR_FIELDS,
                                        _bar_rows(bars))}
        counts = {"bars": sum(len(v) for v in bars.values()),
                  "contracts_with_bars": sum(bool(v) for v in bars.values())}
        if trades_seconds:
            t0 = datetime.fromisoformat(plan["signal_at"].replace("Z", "+00:00"))
            t1 = t0 + timedelta(seconds=trades_seconds)
            trades = fetch_option_series(
                key, secret, "trades", plan["contracts"],
                start=plan["signal_at"],
                end=t1.isoformat().replace("+00:00", "Z"),
                transport=transport, pause=pause, sleep=sleep)
            files["trades.csv"] = _write_csv(day_dir / "trades.csv",
                                             TRADE_FIELDS, _trade_rows(trades))
            counts["trades"] = sum(len(v) for v in trades.values())
        plan_text = json.dumps(plan, indent=2, sort_keys=True) + "\n"
        # newline="\n" keeps the written bytes identical to the hashed text
        # on Windows, where the default would translate to \r\n.
        (day_dir / "plan.json").write_text(plan_text, encoding="utf-8",
                                           newline="\n")
        files["plan.json"] = hashlib.sha256(plan_text.encode()).hexdigest()
        state["tasks"][day] = {"status": "done", "files": files, **counts,
                               "fetched_at": datetime.now(timezone.utc)
                               .isoformat().replace("+00:00", "Z")}
        _save_state(out, state)
        fetched += 1
        log(json.dumps({"day": day, **counts}), flush=True)
    return {"resumed_or_skipped": done, "fetched": fetched,
            "tasks": len(state["tasks"])}


def main(argv=None):
    from forward_capture import load_paper_env
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path,
                        default=Path(__file__).resolve().parent / ".env")
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("archives/options_historical"))
    parser.add_argument("--start", help="first session day, YYYY-MM-DD")
    parser.add_argument("--end", help="last session day, YYYY-MM-DD")
    parser.add_argument("--max-days", type=int,
                        help="stop after fetching this many new days")
    parser.add_argument("--trades-seconds", type=int, default=120,
                        help="tick-trade window after the signal; 0 disables")
    args = parser.parse_args(argv)
    load_paper_env(args.env_file)
    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    summary = acquire(args.csv, args.out, key, secret, start=args.start,
                      end=args.end, max_days=args.max_days,
                      trades_seconds=args.trades_seconds)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
