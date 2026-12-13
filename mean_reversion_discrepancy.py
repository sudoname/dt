"""Registered Triple RSI discrepancy study: proxy replay versus option-chain evidence.

Offline research only. Reads local files, never a broker; promotion always BLOCK.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from mean_reversion_calls import replay_calls
from mean_reversion_ledger import Ledger, decision_id
from mean_reversion_replay import Bar, replay
from williams_r_capture import SYMBOLS, quote_evidence, stock_data
from williams_r_study import ROOT

STUDY_ID = "triple-rsi-discrepancy"
PROTOCOL = "studies/triple_rsi_discrepancy_protocol.md"


def verify_protocol():
    """Refuse to run unless the registered protocol hash matches the file on disk."""
    rows = json.loads((ROOT / "studies/index.json").read_text(encoding="utf-8"))["studies"]
    prereg = next((r for r in rows if r["id"] == STUDY_ID), None)
    if prereg is None:
        raise ValueError("study is not registered")
    digest = hashlib.sha256((ROOT / PROTOCOL).read_text(encoding="utf-8").encode()).hexdigest()
    if digest != prereg["protocol_sha256"]:
        raise ValueError("protocol differs from registered hash")
    return digest, prereg["prior_registry_entries"]


def chain_coverage(ledger_rows, book, complete):
    """Classify every chain snapshot the ledger needed as present or missing.

    A selection snapshot counts as present only when the (symbol, date) pair was
    declared a complete 09:31 chain; quotes alone cannot identify the winning call.
    """
    seen = {}
    for row in ledger_rows:
        sym, entry = row["symbol"], row["entry"]
        needs = [(sym, entry, "09:31:00", "selection",
                  (sym, entry) in complete and bool(book.get((sym, entry, "09:31:00")))),
                 (sym, entry, "09:32:00", "entry",
                  bool(book.get((sym, entry, "09:32:00"))))]
        if row["exit"]:
            needs.append((sym, row["exit"], "09:32:00", "exit",
                          bool(book.get((sym, row["exit"], "09:32:00")))))
        sale = row["option"].get("sale_date")
        if sale and sale != row["exit"]:
            needs.append((sym, sale, "09:32:00", "expiry",
                          bool(book.get((sym, sale, "09:32:00")))))
        for key_sym, day, clock, purpose, present in needs:
            key = (key_sym, day, clock, purpose)
            seen[key] = seen.get(key, False) or present
    snapshots = [{"symbol": s, "date": d, "time_et": t, "purpose": p, "present": v}
                 for (s, d, t, p), v in sorted(seen.items())]
    return {"required": len(snapshots),
            "present": sum(s["present"] for s in snapshots),
            "missing": sum(not s["present"] for s in snapshots),
            "snapshots": snapshots}


def discrepancy_trace(bars, report, strategy):
    """Pair each option-evidence outcome with the underlying-proxy trade it replays."""
    timeline = replay([Bar(b.date, b.open, b.high, b.low, b.close) for b in bars], strategy)
    proxy = {(t["entry"], t["exit"]): t["net"] for t in timeline["trades"]}
    rows = []
    for row in report["ledger"]:
        option = row["option"]
        proxy_net = proxy.get((row["entry"], row["exit"]))
        matched = proxy_net is not None and option["net_usd"] is not None
        entry = {"entry": row["entry"], "exit": row["exit"],
                 "proxy_net_usd": round(proxy_net, 6) if proxy_net is not None else None,
                 "option_status": option["status"], "option_net_usd": option["net_usd"],
                 "matched": matched}
        if matched:
            entry["net_delta_usd"] = round(option["net_usd"] - proxy_net, 6)
            entry["sign_flip"] = (proxy_net > 0) != (option["net_usd"] > 0)
        else:
            entry["reason"] = ("open_underlying_position" if proxy_net is None
                               else option["status"])
        rows.append(entry)
    matched_rows = [r for r in rows if r["matched"]]
    complete = bool(rows) and len(matched_rows) == len(rows)
    outcomes = {
        "opportunities": len(rows), "matched": len(matched_rows), "complete": complete,
        "unmatched_reasons": dict(Counter(r["reason"] for r in rows if not r["matched"])),
        "matched_proxy_net_usd": (round(sum(r["proxy_net_usd"] for r in matched_rows), 6)
                                  if matched_rows else None),
        "matched_option_net_usd": (round(sum(r["option_net_usd"] for r in matched_rows), 6)
                                   if matched_rows else None),
        "matched_net_delta_usd": (round(sum(r["net_delta_usd"] for r in matched_rows), 6)
                                  if matched_rows else None),
        "sign_flips": sum(r.get("sign_flip", False) for r in rows),
        # The registered comparison is only decided on full pairing; a partial
        # match never produces a verdict, it names the missing evidence instead.
        "verdict": None if not complete else (
            "sign_agreement" if not any(r["sign_flip"] for r in matched_rows)
            else "sign_disagreement")}
    return rows, outcomes


def record_cohort(ledger, symbol, strategy, trace_rows, protocol_hash):
    """Idempotently ledger each opportunity: decision plus fill, mark or abstain."""
    new = total = 0
    for row in trace_rows:
        base = {"entry": row["entry"], "exit": row["exit"],
                "option_status": row["option_status"]}
        events = [("decision", row["entry"], base)]
        if row["option_status"] == "closed" and row["option_net_usd"] is not None:
            events.append(("fill", row["exit"],
                           dict(base, option_net_usd=row["option_net_usd"],
                                proxy_net_usd=row["proxy_net_usd"])))
        elif row["option_status"] == "open":
            events.append(("mark", row["entry"], dict(base, note="open_at_cutoff")))
        else:
            events.append(("abstain", row["entry"], base))
        for kind, when, payload in events:
            total += 1
            event_id = decision_id(strategy, symbol, f"{kind}:{when}:{row['entry']}",
                                   protocol_hash)
            new += bool(ledger.record(strategy, symbol, kind, when, payload, event_id))
    return {"recorded": total, "new": new}


def run_study(symbol, bars, spot, book, complete, *, strategy="triple", db=None):
    digest, prior = verify_protocol()
    report = replay_calls(symbol, bars, spot, book, complete, strategy)
    trace, outcomes = discrepancy_trace(bars, report, strategy)
    coverage = chain_coverage(report["ledger"], book, complete)
    out = {"schema": "dt-triple-rsi-discrepancy-v1", "study": STUDY_ID,
           "protocol_sha256": digest, "prior_registry_entries": prior,
           "symbol": symbol, "strategy": strategy, "sessions": report["sessions"],
           "status_counts": report["status_counts"],
           "priced_closed_net_usd": report["priced_closed_net_usd"],
           "pending_signal": report["pending_signal"],
           "trace": trace, "matched_outcomes": outcomes, "chain_coverage": coverage,
           "promotion": "BLOCK", "evidence": "historical_option_chain_snapshots"}
    if db is not None:
        out["ledger_events"] = record_cohort(Ledger(db), symbol, strategy, trace, digest)
    return out


def markdown(report):
    o, c = report["matched_outcomes"], report["chain_coverage"]
    lines = ["# Does the option trade match its underlying proxy?", "",
             f"**{report['symbol']} / {report['strategy']}.** "
             f"{o['opportunities']} opportunities over {report['sessions']} sessions; "
             f"{o['matched']} matched pairs; "
             f"{c['present']} of {c['required']} required chain snapshots present. "
             f"Verdict: {o['verdict'] or 'unresolved'}.", "",
             "A pair is matched only when the proxy trade completed and the call was "
             "priced from captured NBBO end to end. Anything else is named, never "
             "imputed: a missing quote is not a free fill and an open position stays "
             "outside realized numbers.", "",
             "| Entry | Exit | Proxy net $ | Option status | Option net $ | Delta $ |",
             "| --- | --- | ---: | --- | ---: | ---: |"]
    for r in report["trace"]:
        def cell(v):
            return "-" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))
        lines.append("| " + " | ".join([r["entry"], cell(r["exit"]),
                     cell(r["proxy_net_usd"]), r["option_status"],
                     cell(r["option_net_usd"]), cell(r.get("net_delta_usd"))]) + " |")
    lines.extend(["", "## Missing chain evidence", ""])
    missing = [s for s in c["snapshots"] if not s["present"]]
    if missing:
        lines.extend(["| Symbol | Date | Time ET | Purpose |", "| --- | --- | --- | --- |"])
        lines.extend(f"| {s['symbol']} | {s['date']} | {s['time_et']} | {s['purpose']} |"
                     for s in missing)
    else:
        lines.append("Every required snapshot was supplied.")
    lines.extend(["", "## Reproduce", "",
                  "Running with stock data alone produces this coverage audit; Cboe "
                  "chain files price the pairs. Promotion is always BLOCK here.", "",
                  "```sh", "python mean_reversion_discrepancy.py --symbol SPY",
                  "python mean_reversion_discrepancy.py --symbol SPY "
                  "--full-chain chains/*.zip --quotes fills/*.csv", "```", "",
                  "[Registered protocol](../../studies/triple_rsi_discrepancy_protocol.md) "
                  "- [Machine-readable report](triple_rsi_discrepancy.json)"])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", choices=SYMBOLS, default="SPY")
    parser.add_argument("--strategy", choices=("williams", "triple", "combined"),
                        default="triple")
    parser.add_argument("--basket", type=Path, default=Path("archives/sip_basket"))
    parser.add_argument("--full-chain", type=Path, nargs="+", action="extend", default=[])
    parser.add_argument("--quotes", type=Path, nargs="+", action="extend", default=[])
    parser.add_argument("--db", type=Path, default=None,
                        help="optional isolated sqlite ledger for research events")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="also write triple_rsi_discrepancy.{json,md} here")
    args = parser.parse_args(argv)
    bars, spot, _, excluded, source = stock_data(args.symbol, args.basket)
    book, complete = quote_evidence(args.full_chain, args.quotes)
    report = run_study(args.symbol, bars, spot, book, complete,
                       strategy=args.strategy, db=args.db)
    report = {**report, "source": source, "excluded_sessions": excluded}
    print(json.dumps(report, indent=2, allow_nan=False))
    if args.out_dir is not None:
        args.out_dir.mkdir(exist_ok=True, parents=True)
        base = args.out_dir / "triple_rsi_discrepancy"
        base.with_suffix(".json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        base.with_suffix(".md").write_text(markdown(report), encoding="utf-8")


if __name__ == "__main__":
    main()
