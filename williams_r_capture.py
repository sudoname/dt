"""Replay the registered Williams %R share/call comparison with historical NBBO evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import date
import hashlib
from io import TextIOWrapper
import json
import math
from pathlib import Path
from zipfile import ZipFile

from spy_orb import read_days, report_input_sha256, session_bootstrap_mean
from universe_data import inventory
from williams_r_study import CAPITAL, Day, ROOT, fmt, read_daily, replay, sleeve_pnl

SYMBOLS = ("SPY", "AAPL", "NVDA")
SPLIT = "2024-06-10"
PROTOCOL = "studies/williams_r_capture_protocol.md"


def basis(symbol, day):
    """Multiply raw spot by this factor to obtain a common post-split share basis."""
    return .1 if symbol == "NVDA" and day < SPLIT else 1.0


def cohort(day):
    return "train" if day < "2025" else ("validation" if day < "2026" else "holdout")


def stock_data(symbol, basket):
    if symbol == "SPY":
        path = ROOT / "data/spy_1min.csv"
        published = json.loads((ROOT / "results/spy_orb.json").read_text())
        if report_input_sha256(path) != published["input_sha256"]:
            raise ValueError("frozen SPY data mismatch")
        provenance = {"adjustment": "unknown", "published_input_sha256": published["input_sha256"]}
    else:
        path = basket / f"{symbol}_1min.csv"
        meta = json.loads((ROOT / "results/research/multi_symbol_orb.json").read_text())
        expected = meta["input_manifest"]["symbols"][symbol]
        provenance = inventory(path, expected["source"], expected["adjustment"])
        if provenance != expected:
            raise ValueError(f"{symbol} input differs from published SIP archive")
    bars, excluded = read_daily(path)
    minutes, _ = read_days(path)
    adjusted, selection_spot, fill = [], {}, {}
    for b in bars:
        k = basis(symbol, b.date)
        adjusted.append(Day(b.date, b.open*k, b.high*k, b.low*k, b.close*k))
        selection_spot[b.date] = minutes[b.date][0][3]  # 09:30 bar completed at 09:31.
        fill[b.date] = minutes[b.date][2][0]             # 09:32 bar opening trade.
    return adjusted, selection_spot, fill, excluded, provenance


def opportunities(symbol, bars, selection_spot, fill):
    sessions = replay(bars, 2, next_open=True)
    exits = {s.closed.signal_date: i for i, s in enumerate(sessions) if s.closed}
    rows = []
    for s in sessions:
        if s.opened is None:
            continue
        start = s.bar.date
        row = {"symbol": symbol, "signal": s.opened.signal_date, "entry": start,
               "selection_spot_raw": selection_spot[start], "stock_entry_raw": fill[start],
               "exit_signal": None, "exit": None}
        i = exits.get(s.opened.signal_date)
        if i is not None:
            close = bars[i]
            row.update(exit_signal=close.date,
                       reference_pnl=sleeve_pnl(s.bar.open, close.close, 5),
                       reference_100_share_gross=100*(close.close-s.bar.open)/basis(symbol, start))
            if i + 1 < len(bars):
                end = bars[i+1].date
                proceeds = fill[end] * basis(symbol, end) / basis(symbol, start)
                gross = 100 * (proceeds - fill[start])
                row.update(exit=end, stock_exit_raw=fill[end], stock_100_share_gross=gross,
                           upside_hurdle_usd=.8*max(0, gross),
                           share_pnl=sleeve_pnl(fill[start], proceeds, 5))
        rows.append(row)
    return rows, sessions[-1].pending_next_open


def number(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def read_chain_csv(stream, book):
    """Cboe Option Quote Intervals use Eastern end-of-interval timestamps."""
    rows = csv.DictReader(stream)
    required = {"underlying_symbol", "root", "option_type", "quote_datetime",
                "expiration", "strike", "bid", "ask", "bid_size", "ask_size"}
    if not required <= set(rows.fieldnames or []):
        raise ValueError("expected Cboe NBBO quote interval columns")
    for r in rows:
        symbol = r["underlying_symbol"]
        if symbol not in SYMBOLS or r["root"] != symbol or r["option_type"] != "C":
            continue
        day, clock = r["quote_datetime"].split(" ")
        if clock not in ("09:31:00", "09:32:00"):
            continue
        expiry = date.fromisoformat(r["expiration"]).isoformat()
        strike = number(r["strike"])
        if strike is None or strike <= 0:
            raise ValueError("invalid standard-call strike")
        bucket = book.setdefault((symbol, day, clock), {})
        key = (expiry, strike)
        quote = {k: number(r.get(k)) for k in ("bid", "ask", "bid_size", "ask_size", "delta")}
        if key in bucket and bucket[key] != quote:
            raise ValueError(f"conflicting snapshots for {symbol} {day} {clock} {key}")
        bucket[key] = quote


def read_quotes(paths):
    book = {}
    for path in paths:
        if path.suffix.lower() == ".zip":
            with ZipFile(path) as archive:
                members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
                if not members:
                    raise ValueError(f"no Cboe CSV in {path.name}")
                for name in members:
                    with archive.open(name) as raw, TextIOWrapper(raw, encoding="utf-8-sig") as stream:
                        read_chain_csv(stream, book)
        else:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                read_chain_csv(stream, book)
    return book


def valid_market(q):
    return q is not None and all(q[k] is not None for k in ("bid", "ask", "bid_size", "ask_size")) and (
        0 < q["bid"] <= q["ask"] and q["bid_size"] >= 0 and q["ask_size"] >= 0
        and q["bid_size"] % 1 == 0 and q["ask_size"] % 1 == 0)


def select_call(chain, row):
    ranked = []
    for (expiry, strike), q in chain.items():
        dte = (date.fromisoformat(expiry) - date.fromisoformat(row["entry"])).days
        if not 25 <= dte <= 35 or strike >= row["selection_spot_raw"]:
            continue
        if not valid_market(q):
            # No two-sided market cannot qualify. Missing fields prevent verification.
            if any(q[k] is None for k in ("bid", "ask", "bid_size", "ask_size")):
                return None, "unresolved_selection_market"
            continue
        if min(q["bid_size"], q["ask_size"]) < 1:
            continue
        if q["delta"] is None or not 0 <= q["delta"] <= 1:
            return None, "unresolved_selection_delta"
        if .85 <= q["delta"] <= .95:
            rank = (abs(dte-30), round(abs(q["delta"]-.90), 9), round(q["ask"]-q["bid"], 9),
                    expiry, strike)
            ranked.append((rank, (expiry, strike)))
    return (min(ranked)[1], "selected") if ranked else (None, "miss_no_eligible_contract")


def option_trade(row, book, complete, *, last_day):
    sym, start = row["symbol"], row["entry"]
    selection = book.get((sym, start, "09:31:00"), {})
    if (sym, start) not in complete or not selection:
        return {"status": "unresolved_chain", "net_usd": None}
    key, status = select_call(selection, row)
    if key is None:
        return {"status": status, "net_usd": 0.0 if status.startswith("miss_") else None}
    expiry, strike = key
    result = {"expiry": expiry, "strike": strike, "selection_nbbo": selection[key], "net_usd": None}
    entry = book.get((sym, start, "09:32:00"), {}).get(key)
    result["entry_nbbo"] = entry
    if not valid_market(entry):
        return dict(result, status="unresolved_entry_quote")
    if entry["ask_size"] < 1:
        return dict(result, status="miss_entry_depth", net_usd=0.0)
    debit = 100 * entry["ask"] + 1
    if debit > CAPITAL:
        return dict(result, status="miss_budget", net_usd=0.0)
    end = row["exit"]
    if end is None and expiry > last_day:
        return dict(result, status="open", debit_usd=debit)
    sale = min(end or expiry, expiry)
    contracts = 10 if sym == "NVDA" and start < SPLIT <= sale else 1
    sale_key = (expiry, round(strike / contracts, 3))
    bid = book.get((sym, sale, "09:32:00"), {}).get(sale_key)
    result.update(sale_date=sale, sale_strike=sale_key[1], sale_contracts=contracts, exit_nbbo=bid)
    if not valid_market(bid) or bid["bid_size"] < contracts:
        return dict(result, status="unresolved_exit")
    return dict(result, status="closed", net_usd=round(contracts*(100*bid["bid"]-1)-debit, 6))


def option_metrics(rows):
    positive = [r for r in rows if r["stock_100_share_gross"] > 0]
    denom = sum(r["stock_100_share_gross"] for r in positive)
    capture = None
    if denom and all(r["option"]["net_usd"] is not None for r in positive):
        capture = 100 * sum(r["option"]["net_usd"] for r in positive) / denom
    values = [r["option"]["net_usd"] for r in rows]
    net = sum(values) if values and None not in values else None
    outcome = "unresolved"
    if net is not None and capture is not None:
        outcome = "met both targets" if capture >= 80 and net > 0 else "did not meet both targets"
    return {"outcome": outcome, "status_counts": dict(Counter(r["option"]["status"] for r in rows)),
            "positive_stock_moves": len(positive), "upside_100_share_gross": round(denom, 2),
            "upside_hurdle_usd": round(.8*denom, 2), "upside_capture_pct": capture,
            "net_usd": net, "mean_net_usd_per_opportunity": net / len(rows) if net is not None else None}


def summarize(bars, rows):
    periods = {}
    for name in ("train", "validation", "holdout"):
        days = [b for b in bars if cohort(b.date) == name]
        closed = [r for r in rows if r["exit"] and cohort(r["exit"]) == name]
        reference = [r for r in rows if r["exit_signal"] and cohort(r["exit_signal"]) == name]
        nets = [r["share_pnl"] for r in closed]
        gains, losses = sum(n for n in nets if n > 0), -sum(n for n in nets if n < 0)
        trades = [{"date": r["exit"], "pnl": {"5": r["share_pnl"]}} for r in closed]
        periods[name] = {
            "first": days[0].date, "last": days[-1].date, "sessions": len(days),
            "next_open_to_signal_close": {"trades":len(reference),
                "net_usd":round(sum(r["reference_pnl"] for r in reference),2),
                "upside_hurdle_usd": round(.8*sum(max(0,r["reference_100_share_gross"]) for r in reference),2)},
            "matched_shares": {"trades": len(closed), "wins": sum(n > 0 for n in nets),
                "losses": sum(n < 0 for n in nets), "win_rate_pct": 100*sum(n > 0 for n in nets)/len(nets) if nets else None,
                "profit_factor": gains/losses if losses else ("infinity" if gains else None),
                "net_usd": round(sum(nets),2), "mean_net_usd_per_trade": sum(nets)/len(nets) if nets else None,
                "mean_per_session_95ci": session_bootstrap_mean([d.date for d in days], trades, 5),
                "buy_hold_pct": sleeve_pnl(days[0].open, days[-1].close, 5)/CAPITAL*100},
            "calls": option_metrics(closed),
        }
    return periods


def quote_evidence(full_files, partial_files):
    book = read_quotes(full_files)
    complete = {(s, d) for s, d, t in book if t == "09:31:00"}
    extra = read_quotes(partial_files)
    for timestamp, quotes in extra.items():
        dest = book.setdefault(timestamp, {})
        for key, quote in quotes.items():
            if key in dest and dest[key] != quote:
                raise ValueError(f"conflicting NBBO evidence for {timestamp} {key}")
            dest[key] = quote
    return book, complete


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(basket, full_files=(), partial_files=()):
    rows = json.loads((ROOT / "studies/index.json").read_text())["studies"]
    prereg = next(r for r in rows if r["id"] == "williams-r-option-capture")
    digest = hashlib.sha256((ROOT / PROTOCOL).read_text().encode()).hexdigest()
    if digest != prereg["protocol_sha256"]:
        raise ValueError("protocol differs from registered hash")
    book, complete = quote_evidence(full_files, partial_files)
    report = {"schema": "dt-williams-capture-v1", "protocol_sha256": digest,
              "prior_registry_entries": prereg["prior_registry_entries"], "symbols": {},
              "option_files": [{"file": p.name, "sha256": file_sha(p), "full_chain": full}
                               for files, full in [(full_files, True), (partial_files, False)]
                               for p in files]}
    for sym in SYMBOLS:
        bars, spot, fill, excluded, provenance = stock_data(sym, basket)
        rows, pending = opportunities(sym, bars, spot, fill)
        for row in rows:
            row["option"] = option_trade(row, book, complete, last_day=bars[-1].date)
        stats = summarize(bars, rows)
        report["symbols"][sym] = {"source": provenance, "complete_sessions": len(bars),
                                  "excluded_sessions": excluded, "cohorts": stats, "ledger": rows,
                                  "pending_entry_at_cutoff": pending,
                                  "unfinished_stock_opportunities": sum(not r["exit"] for r in rows)}
    return report


def quote_requests(report):
    """Deduplicate snapshots. Exit contract becomes known after processing a full entry chain."""
    requests = set()
    for sym, arm in report["symbols"].items():
        for row in arm["ledger"]:
            requests.add((sym, row["entry"], "09:31:00", "selection", "all standard calls, 25-35 DTE, include Greeks"))
            requests.add((sym, row["entry"], "09:32:00", "entry", "same listed calls, NBBO with sizes"))
            if row["exit"]:
                requests.add((sym, row["exit"], "09:32:00", "exit", "selected series or full standard-call snapshot"))
            q = row["option"]
            if q.get("sale_date") and q["sale_date"] != row["exit"]:
                requests.add((sym, q["sale_date"], "09:32:00", "expiry", "selected series, NBBO with sizes"))
    return sorted(requests)


def markdown(report):
    holdout = {sym: arm["cohorts"]["holdout"] for sym, arm in report["symbols"].items()}
    outcomes = ", ".join(f"{sym}: {period['calls']['outcome']}" for sym, period in holdout.items())
    total = sum(period["matched_shares"]["trades"] for period in holdout.values())
    priced = sum(period["calls"]["status_counts"].get("closed", 0) for period in holdout.values())
    lines = ["# How much of the rebound did the call capture?", "",
             f"**Holdout option result.** {outcomes}. Historical quotes price {priced} "
             f"of {total} completed underlying opportunities, with known missed entries tabulated below.", "",
             "The registered test compares one 0.90-delta call with 100 entry-date shares. "
             "Upside capture uses positive stock moves. Net expectancy includes every completed opportunity, "
             "losses and confirmed missed entries. The matched stock and call use the same 09:32 ET windows.",
             "", "| Symbol | Cohort | Stock trades | Share win % / PF | Net shares, $5k | "
             "95% CI, $/session | Buy & hold % | Winning stock moves | 80% hurdle, $ | "
             "Call fills / misses / unknown | Call capture % | Call net $ / mean $ |",
             "| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: |"]
    for sym, arm in report["symbols"].items():
        for phase, period in arm["cohorts"].items():
            s, c = period["matched_shares"], period["calls"]
            counts = c["status_counts"]
            misses = sum(n for k, n in counts.items() if k.startswith("miss_"))
            unknown = sum(n for k, n in counts.items() if k.startswith("unresolved_"))
            lo, hi = s["mean_per_session_95ci"]
            cells = [sym, phase, str(s["trades"]), f"{fmt(s['win_rate_pct'],1)} / {fmt(s['profit_factor'])}",
                     fmt(s["net_usd"]), f"[{lo:.3f}, {hi:.3f}]", fmt(s["buy_hold_pct"]),
                     str(c["positive_stock_moves"]), fmt(c["upside_hurdle_usd"]),
                     f"{counts.get('closed', 0)} / {misses} / {unknown}",
                     fmt(c["upside_capture_pct"]), f"{fmt(c['net_usd'])} / {fmt(c['mean_net_usd_per_opportunity'])}"]
            lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "An em dash denotes an unmeasured or undefined value. A confirmed miss earns zero. "
                  "Missing quotes leave option P&L unresolved. The 80% hurdle is a dollar target on "
                  "100 shares per winning opportunity, distinct from the after-cost P&L on the $5,000 sleeve.",
                  "", "## What the execution delay changed", "",
                  "The reference buys at the next open and sells at the close that produces the exit signal. "
                  "The matched replay buys at 09:32 and sells at 09:32 on the first complete session after the exit signal. "
                  "For both share replays the fixed sleeve pays 5 bps plus $1 each side. A cohort follows its actual exit date.",
                  "", "| Symbol | Holdout reference trades | Reference net $ | Reference 80% hurdle $ | "
                  "Matched trades | Matched net $ | Unfinished stock opportunities at cutoff |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for sym, arm in report["symbols"].items():
        c = arm["cohorts"]["holdout"]
        ref, pair = c["next_open_to_signal_close"], c["matched_shares"]
        lines.append(f"| {sym} | {ref['trades']} | {fmt(ref['net_usd'])} | {fmt(ref['upside_hurdle_usd'])} | "
                     f"{pair['trades']} | {fmt(pair['net_usd'])} | {arm['unfinished_stock_opportunities']} |")
    lines.extend(["", "## Evidence", "",
                  "SPY uses the parent’s frozen bars, whose corporate-action adjustment is unknown. "
                  "AAPL and NVDA use verified raw Alpaca SIP bars. NVDA’s ten-for-one split is applied to "
                  "signal history and share/contract quantities across June 10, 2024. No separate cash dividends are credited.",
                  "", f"{len(report['option_files'])} historical option quote files were supplied to this run. "
                  "The JSON records hashes, entry and exit dates, the share moves, and the exact result or evidence gap for each call.",
                  "", "The coordinated stock and option times avoid a fill on the close that first revealed the exit. "
                  "Stock minute opens and displayed option quotes are execution proxies. Actual fills can differ. "
                  "SPY’s holdout has already been inspected. The three named symbols do not establish a generalizable edge.",
                  "", "[Registered rules](../../studies/williams_r_capture_protocol.md) · "
                  "[Trade ledger](williams_r_capture.json) · [Required Eastern-time snapshots](williams_r_capture_quotes.csv)",
                  "", "## Reproduce", "",
                  "Point the script at the archived SIP basket. Supply Cboe Option Quote Intervals CSVs or "
                  "single-level ZIPs. Include Calcs on the 09:31 full standard-call chains. The "
                  "`--full-chain` flag declares that every supplied selection snapshot covers all potentially "
                  "eligible calls. Use `--quotes` for partial series to support fills. A partial entry chain "
                  "alone cannot identify the winning contract. Running with stock data alone produces the coverage audit.",
                  "", "```sh", "python williams_r_capture.py --basket archives/sip_basket",
                  "python williams_r_capture.py --basket archives/sip_basket --full-chain /data/chains/*.zip --quotes /data/fills/*.csv",
                  "```"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--basket", type=Path, default=Path("archives/sip_basket"))
    parser.add_argument("--full-chain", type=Path, nargs="+", action="extend", default=[],
                        help="Cboe CSV/ZIP files with complete eligible chains at 09:31 ET")
    parser.add_argument("--quotes", type=Path, nargs="+", action="extend", default=[],
                        help="Cboe CSV/ZIP files containing additional fill snapshots")
    parser.add_argument("--out-dir", type=Path, default=Path("results/research"))
    args = parser.parse_args()
    report = run(args.basket, args.full_chain, args.quotes)
    args.out_dir.mkdir(exist_ok=True, parents=True)
    base = args.out_dir / "williams_r_capture"
    base.with_suffix(".json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    base.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    with (args.out_dir / "williams_r_capture_quotes.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["symbol", "date", "time_et", "purpose", "needed"])
        writer.writerows(quote_requests(report))


if __name__ == "__main__":
    main()
