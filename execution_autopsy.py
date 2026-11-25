"""Execution-cost autopsy from captured option NBBO snapshots and paper fills.

Read-only research: quantifies the structural cost of trading the selected SPY
contracts (quoted spread, theta decay) from the option-capture ledger, and
decomposes each completed paper round trip into mid-to-mid move versus entry
and exit slippage against the nearest captured NBBO. Paper fills are simulated
and indicative quotes are delayed/modified; nothing here is live execution
proof. Promotion stays blocked; the frozen forward protocol is untouched.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from gap_study import _quantiles

SCHEMA = "dt-execution-autopsy-v1"
OCC = re.compile(r"\d{6}[CP]\d{8}$")
MAX_QUOTE_AGE = 120.0
DECISION_WINDOW = 600.0


def _ts(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def read_events(path, kinds):
    """Parsed evidence rows for the given kinds, read-only, observed order."""
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        marks = ",".join("?" for _ in kinds)
        rows = db.execute(
            "SELECT kind, candidate_id, observed_at, source_at, payload_json "
            f"FROM evidence WHERE kind IN ({marks}) "
            "ORDER BY observed_at, event_id", tuple(kinds)).fetchall()
    finally:
        db.close()
    return [{"kind": kind, "candidate_id": candidate, "observed_at": observed,
             "source_at": source, "payload": json.loads(payload)}
            for kind, candidate, observed, source, payload in rows]


def _quote_rows(option_events):
    """Fresh NBBO rows with sane bid/ask from option_chain_quote events."""
    rows = []
    for event in option_events:
        payload = event["payload"]
        if payload.get("quality") != "fresh":
            continue
        snapshot = payload.get("snapshot") or {}
        quote = snapshot.get("latestQuote") or {}
        try:
            bid, ask = float(quote["bp"]), float(quote["ap"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 < bid <= ask:
            continue
        greeks = snapshot.get("greeks") or {}
        contract = payload.get("contract") or {}
        rows.append({"symbol": contract.get("symbol"),
                     "right": contract.get("type"),
                     "day": str(event["observed_at"])[:10],
                     "at": _ts(event["source_at"] or event["observed_at"]),
                     "bid": bid, "ask": ask, "mid": (bid + ask) / 2,
                     "spread_pct": (ask - bid) / ((bid + ask) / 2),
                     "theta": greeks.get("theta"),
                     "iv": snapshot.get("impliedVolatility")})
    return rows


def _median(values):
    return _quantiles(values, points=(0.5,))[0] if values else None


def structural_costs(option_events):
    """Quoted-spread and theta economics of the captured contract universe."""
    rows = _quote_rows(option_events)
    if not rows:
        return {"usable_quotes": 0}
    spreads = [row["spread_pct"] for row in rows]
    out = {"usable_quotes": len(rows),
           "days": sorted({row["day"] for row in rows}),
           "median_mid_dollars": _median([row["mid"] for row in rows]),
           "spread_pct_of_mid_quartiles": _quantiles(spreads),
           "by_right": {}, "by_day": {}}
    for right in sorted({row["right"] for row in rows if row["right"]}):
        subset = [row["spread_pct"] for row in rows if row["right"] == right]
        out["by_right"][right] = {"quotes": len(subset),
                                  "spread_pct_quartiles": _quantiles(subset)}
    for day in out["days"]:
        subset = [row["spread_pct"] for row in rows if row["day"] == day]
        out["by_day"][day] = {"quotes": len(subset),
                              "median_spread_pct": _median(subset)}
    withs = [row for row in rows if isinstance(row["theta"], (int, float))
             and row["mid"] > 0]
    if withs:
        decay = [-row["theta"] / row["mid"] for row in withs]
        median_decay = _median(decay)
        out["theta"] = {
            "quotes_with_greeks": len(withs),
            "median_theta_dollars": _median([row["theta"] for row in withs]),
            "median_daily_decay_pct_of_mid": median_decay,
            "per_hour_decay_pct_of_mid_estimate": (
                median_decay / 6.5 if median_decay is not None else None),
            "note": "per-hour figure assumes decay spread over the 6.5h session; estimate only",
        }
        ivs = [row["iv"] for row in rows if isinstance(row["iv"], (int, float))]
        out["median_implied_vol"] = _median(ivs)
    return out


def parse_fills(forward_events):
    """Normalized FILL rows from account_activity events."""
    fills = []
    for event in forward_events:
        if event["kind"] != "account_activity":
            continue
        payload = event["payload"]
        if str(payload.get("activity_type") or "").upper() != "FILL":
            continue
        try:
            fills.append({"symbol": str(payload["symbol"]),
                          "side": str(payload["side"]),
                          "qty": float(payload["qty"]),
                          "price": float(payload["price"]),
                          "at": _ts(payload["transaction_time"])})
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(fills, key=lambda fill: fill["at"])


def round_trips(fills):
    """FIFO buy->sell pairing per OCC option symbol; equities counted only."""
    trips = []
    lots = {}
    equity_fills = 0
    orphan_sell_qty = 0.0
    for fill in fills:
        if not OCC.search(fill["symbol"]):
            equity_fills += 1
            continue
        queue = lots.setdefault(fill["symbol"], [])
        if fill["side"] == "buy":
            queue.append({"qty": fill["qty"], "price": fill["price"],
                          "at": fill["at"]})
            continue
        remaining = fill["qty"]
        while remaining > 0 and queue:
            lot = queue[0]
            take = min(lot["qty"], remaining)
            trips.append({"symbol": fill["symbol"], "qty": take,
                          "entry_price": lot["price"], "entry_at": lot["at"],
                          "exit_price": fill["price"], "exit_at": fill["at"]})
            lot["qty"] -= take
            remaining -= take
            if lot["qty"] <= 0:
                queue.pop(0)
        orphan_sell_qty += remaining
    open_qty = sum(lot["qty"] for queue in lots.values() for lot in queue)
    return trips, {"equity_fills_excluded": equity_fills,
                   "open_option_qty": open_qty,
                   "orphan_sell_qty": orphan_sell_qty}


def nearest_mid(quote_rows, symbol, when, max_age=MAX_QUOTE_AGE):
    """(mid, age_seconds) of the closest fresh NBBO for symbol, else Nones."""
    best = None
    for row in quote_rows:
        if row["symbol"] != symbol:
            continue
        age = abs((row["at"] - when).total_seconds())
        if age <= max_age and (best is None or age < best[1]):
            best = (row["mid"], age)
    return best if best else (None, None)


def _sell_decisions(forward_events):
    out = []
    for event in forward_events:
        if event["kind"] != "sell_decision":
            continue
        payload = event["payload"]
        out.append({"at": _ts(event["observed_at"]),
                    "exit_reason": payload.get("exit_reason"),
                    "bid_at_decision": payload.get("option_bid_at_decision")})
    return out


def decompose_trips(trips, quote_rows, decisions):
    """Attach NBBO mids, slippage decomposition and exit reasons per trip."""
    out = []
    for trip in trips:
        entry_mid, entry_age = nearest_mid(quote_rows, trip["symbol"],
                                           trip["entry_at"])
        exit_mid, exit_age = nearest_mid(quote_rows, trip["symbol"],
                                         trip["exit_at"])
        scale = 100 * trip["qty"]
        row = {"symbol": trip["symbol"], "qty": trip["qty"],
               "entry_at": trip["entry_at"].isoformat(),
               "exit_at": trip["exit_at"].isoformat(),
               "entry_price": trip["entry_price"],
               "exit_price": trip["exit_price"],
               "pnl_dollars": round(
                   (trip["exit_price"] - trip["entry_price"]) * scale, 2),
               "entry_mid": entry_mid, "entry_quote_age_s": entry_age,
               "exit_mid": exit_mid, "exit_quote_age_s": exit_age}
        if entry_mid is not None and exit_mid is not None:
            row["mid_move_dollars"] = round((exit_mid - entry_mid) * scale, 2)
            row["entry_slippage_dollars"] = round(
                (trip["entry_price"] - entry_mid) * scale, 2)
            row["exit_slippage_dollars"] = round(
                (exit_mid - trip["exit_price"]) * scale, 2)
        nearby = [d for d in decisions
                  if 0 <= (trip["exit_at"] - d["at"]).total_seconds()
                  <= DECISION_WINDOW]
        if nearby:
            decision = max(nearby, key=lambda d: d["at"])
            row["exit_reason"] = decision["exit_reason"]
            bid = decision["bid_at_decision"]
            row["decision_bid"] = bid
            if isinstance(bid, (int, float)):
                row["exit_fill_minus_decision_bid_dollars"] = round(
                    (trip["exit_price"] - bid) * scale, 2)
        out.append(row)
    return out


def _total(rows, key):
    values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
    return round(sum(values), 2) if values else None


def build_report(option_events, forward_events, *, now=None):
    trips, counts = round_trips(parse_fills(forward_events))
    detailed = decompose_trips(trips, _quote_rows(option_events),
                               _sell_decisions(forward_events))
    return {
        "schema": SCHEMA,
        "generated_at_utc": (now or datetime.now(timezone.utc)).isoformat(),
        "evidence": "captured indicative NBBO snapshots and simulated paper fills; not live execution proof",
        "structural": structural_costs(option_events),
        "fills": {**counts, "round_trips": len(detailed), "trips": detailed,
                  "total_pnl_dollars": _total(detailed, "pnl_dollars"),
                  "total_mid_move_dollars": _total(detailed,
                                                   "mid_move_dollars"),
                  "total_entry_slippage_dollars": _total(
                      detailed, "entry_slippage_dollars"),
                  "total_exit_slippage_dollars": _total(
                      detailed, "exit_slippage_dollars")},
        "promotion": "blocked; research study only, frozen forward protocol unchanged",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--options-db", type=Path,
                        default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--forward-db", type=Path,
                        default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/execution_autopsy.json"))
    args = parser.parse_args(argv)
    report = build_report(
        read_events(args.options_db, ("option_chain_quote",)),
        read_events(args.forward_db, ("account_activity", "sell_decision")))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8",
                   newline="\n")
    tmp.replace(args.out)
    summary = {"structural": {key: report["structural"].get(key)
                              for key in ("usable_quotes",
                                          "spread_pct_of_mid_quartiles",
                                          "median_mid_dollars", "theta")},
               "fills": report["fills"]}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
