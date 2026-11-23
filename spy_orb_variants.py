"""Backtest variants of the SPY 15-minute ORB for comparison with the live rule.

Variants (all long-only, same stop-first/flat-15:55 conventions as spy_orb.py):
  current : first 5m close > 15m range high, window 09:50-11:00 (the live rule)
  2a      : current + re-entry after a stop-out, still within 09:50-11:00, max 2 entries
  2b      : current + re-entry after a stop-out, window extended to 15:00, max 3 entries
  3a      : single entry, but breakout window extended 09:50-15:00
  3b      : morning ORB (current) + independent afternoon ORB (13:00-13:15 range,
            breakout 13:20-15:00, midpoint stop, 1R target)

Reuses read_days / exit_trade / price_pnl / sizing from spy_orb.py so results
are directly comparable. Costs are bps per side on the underlying + $1/side fee.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from spy_orb import read_days, exit_trade, price_pnl, session_bootstrap_mean

BPS_LEVELS = (0, 5, 10, 20)
FEE = 1.0
MAX_LOSS = 50.0
CASH = 5000.0
HOLDOUT = "2026-01-01"


def plan_at(bars, end, range_high, range_low):
    """Entry plan from a completed 5-minute close above range_high at bar `end`."""
    if bars[end][3] <= range_high:
        return None
    entry_i = end + 1
    entry = bars[entry_i][0]
    stop = (range_high + range_low) / 2
    if entry <= stop:
        return None
    return {"entry_index": entry_i, "entry": entry, "stop": stop,
            "target": entry + (entry - stop),
            "range_high": range_high, "range_low": range_low}


def size(plan):
    risk_share = plan["entry"] - plan["stop"]
    return min(math.floor((MAX_LOSS - 2 * FEE) /
                          (risk_share + 2 * plan["entry"] * 5 / 10_000)),
               math.floor((CASH - FEE) / (plan["entry"] * (1 + 5 / 10_000))))


def make_trade(date, bars, plan, label):
    outcome = exit_trade(bars, plan)
    qty = size(plan)
    if qty < 1:
        return None
    trade = {"date": date, "leg": label,
             "entry_at_et": "%02d:%02d" % divmod(570 + plan["entry_index"], 60),
             "exit_at_et": "%02d:%02d" % divmod(570 + outcome["exit_index"], 60),
             "entry": round(plan["entry"], 4), "stop": round(plan["stop"], 4),
             "target": round(plan["target"], 4), "exit": round(outcome["exit"], 4),
             "outcome": outcome["outcome"], "shares": qty,
             "cohort": "holdout" if date >= HOLDOUT else "development"}
    trade["pnl"] = {str(b): price_pnl(plan, outcome, qty, b, 0 if b == 0 else FEE)
                    for b in BPS_LEVELS}
    trade["_exit_index"] = outcome["exit_index"]
    return trade


def morning_range(bars):
    return max(b[1] for b in bars[:15]), min(b[2] for b in bars[:15])


def first_breakout(bars, range_high, range_low, ends):
    for end in ends:
        plan = plan_at(bars, end, range_high, range_low)
        if plan:
            return plan
    return None


def day_current(date, bars):
    hi, lo = morning_range(bars)
    plan = first_breakout(bars, hi, lo, range(19, 90, 5))
    t = plan and make_trade(date, bars, plan, "orb")
    return [t] if t else []


def day_reentry(date, bars, last_end, max_entries):
    """Variant 2: re-enter after a stop-out on the next 5m close back above the high."""
    hi, lo = morning_range(bars)
    trades, cursor = [], 19
    while len(trades) < max_entries:
        plan = first_breakout(bars, hi, lo, range(cursor, last_end, 5))
        if not plan:
            break
        t = make_trade(date, bars, plan, "orb" if not trades else
                       "reentry%d" % len(trades))
        if not t:
            break
        trades.append(t)
        if t["outcome"] != "stop":
            break  # target or flat ends the day; only stop-outs re-arm
        # next 5m boundary strictly after the exit bar
        cursor = t["_exit_index"] + (4 - t["_exit_index"] % 5) + 5
    return trades


def day_extended(date, bars):
    """Variant 3a: single entry, breakout window 09:50-15:00."""
    hi, lo = morning_range(bars)
    plan = first_breakout(bars, hi, lo, range(19, 330, 5))
    t = plan and make_trade(date, bars, plan, "orb_ext")
    return [t] if t else []


def day_afternoon(date, bars):
    """Variant 3b: morning ORB plus an independent 13:00-13:15 afternoon ORB."""
    trades = day_current(date, bars)
    hi = max(b[1] for b in bars[210:225])
    lo = min(b[2] for b in bars[210:225])
    plan = first_breakout(bars, hi, lo, range(229, 330, 5))
    if plan:
        t = make_trade(date, bars, plan, "pm_orb")
        if t:
            trades.append(t)
    return trades


VARIANTS = {
    "current": day_current,
    "2a_reentry_window": lambda d, b: day_reentry(d, b, 90, 2),
    "2b_reentry_allday": lambda d, b: day_reentry(d, b, 330, 3),
    "3a_extended_window": day_extended,
    "3b_am_plus_pm_orb": day_afternoon,
}


def summarize(days, trades):
    out = {}
    for cohort in ("development", "holdout", "all"):
        subset = [t for t in trades if cohort == "all" or t["cohort"] == cohort]
        rel_days = [d for d in days if cohort == "all" or
                    (d >= HOLDOUT) == (cohort == "holdout")]
        out[cohort] = {
            "sessions": len(rel_days), "trades": len(subset),
            "targets": sum(t["outcome"] == "target" for t in subset),
            "stops": sum(t["outcome"] == "stop" for t in subset),
            "flats": sum(t["outcome"] == "flat" for t in subset),
            "by_cost_bps_per_side": {str(b): {
                "net_pnl": round(sum(t["pnl"][str(b)] for t in subset), 2),
                "avg_pnl": round(sum(t["pnl"][str(b)] for t in subset) /
                                 len(subset), 2) if subset else None,
                "mean_per_session_95ci": bootstrap(rel_days, subset, b),
                "wins": sum(t["pnl"][str(b)] > 0 for t in subset)}
                for b in BPS_LEVELS}}
    return out


def bootstrap(days, subset, bps):
    """Per-session bootstrap; multiple trades on a day are summed first."""
    daily = {}
    for t in subset:
        daily[t["date"]] = daily.get(t["date"], 0.0) + t["pnl"][str(bps)]
    pseudo = [{"date": d, "pnl": {str(bps): p}} for d, p in daily.items()]
    return session_bootstrap_mean(days, pseudo, bps)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    ap.add_argument("--out", type=Path, default=Path("results/spy_orb_variants.json"))
    args = ap.parse_args()
    days, excluded = read_days(args.csv)

    report = {"sessions_complete": len(days), "sessions_excluded": excluded,
              "holdout_start": HOLDOUT, "variants": {}}
    for name, fn in VARIANTS.items():
        trades = []
        for date, bars in days.items():
            trades.extend(fn(date, bars))
        for t in trades:
            t.pop("_exit_index", None)
        report["variants"][name] = {"summaries": summarize(days, trades),
                                    "trades": trades}

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Console comparison table
    print(f"sessions={len(days)}  excluded={excluded}  holdout>={HOLDOUT}\n")
    hdr = f"{'variant':<20}{'cohort':<12}{'trades':>7}{'tgt':>5}{'stp':>5}{'flat':>5}" \
          + "".join(f"{'net@'+str(b)+'bps':>12}" for b in BPS_LEVELS)
    print(hdr)
    print("-" * len(hdr))
    for name, data in report["variants"].items():
        for cohort in ("development", "holdout", "all"):
            s = data["summaries"][cohort]
            row = f"{name:<20}{cohort:<12}{s['trades']:>7}{s['targets']:>5}" \
                  f"{s['stops']:>5}{s['flats']:>5}"
            for b in BPS_LEVELS:
                row += f"{s['by_cost_bps_per_side'][str(b)]['net_pnl']:>12.2f}"
            print(row)
        print()


if __name__ == "__main__":
    main()
