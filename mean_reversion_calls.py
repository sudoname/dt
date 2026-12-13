"""Offline DT daily-signal replay against the historical option-chain reader."""

import argparse
from collections import Counter
import json
from pathlib import Path

from mean_reversion_replay import Bar, replay
from williams_r_capture import SYMBOLS, option_trade, quote_evidence, stock_data


def replay_calls(symbol, bars, selection_spot, book, complete, strategy):
    if not bars:
        raise ValueError("no complete daily sessions")
    timeline = replay([Bar(b.date, b.open, b.high, b.low, b.close) for b in bars], strategy)
    opportunities = [(trade["entry"], trade["exit"]) for trade in timeline["trades"]]
    if timeline["open_position"]:
        opportunities.append((timeline["open_position"][0], None))

    rows = []
    for entry, exit_date in opportunities:
        row = {"symbol": symbol, "entry": entry, "exit": exit_date,
               "selection_spot_raw": selection_spot[entry]}
        result = option_trade(row, book, complete, last_day=bars[-1].date)
        rows.append({**row, "option": result})

    statuses = Counter(row["option"]["status"] for row in rows)
    observed = [row["option"]["net_usd"] for row in rows
                if row["option"]["status"] == "closed"]
    return {"symbol": symbol, "strategy": strategy, "sessions": len(bars),
            "status_counts": dict(statuses), "ledger": rows,
            "priced_closed_net_usd": round(sum(observed), 6) if observed else None,
            "pending_signal": timeline["pending_signal"], "promotion": "BLOCK"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", choices=SYMBOLS, default="SPY")
    parser.add_argument("--strategy", choices=("williams", "triple", "combined"), required=True)
    parser.add_argument("--basket", type=Path, default=Path("archives/sip_basket"))
    parser.add_argument("--full-chain", type=Path, nargs="+", action="extend", default=[])
    parser.add_argument("--quotes", type=Path, nargs="+", action="extend", default=[])
    args = parser.parse_args(argv)
    bars, spot, _, excluded, source = stock_data(args.symbol, args.basket)
    book, complete = quote_evidence(args.full_chain, args.quotes)
    report = replay_calls(args.symbol, bars, spot, book, complete, args.strategy)
    print(json.dumps({**report, "source": source, "excluded_sessions": excluded},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
