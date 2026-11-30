"""Price-derived test of the vendor's 15-minute ORB idea.

No broker calls, options marks, news lookups, or same-bar fills. The 1-minute
input timestamps are UTC bar starts. Signals use only completed 5-minute bars.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from collections import defaultdict
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
OPEN = time(9, 30)
FLAT = time(15, 55)
EXPECTED = tuple(range(9 * 60 + 30, 16 * 60))


def read_days(path: Path, *, with_volume=False):
    """Reject an entire session when any minute is absent or duplicated."""
    days = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            stamp = datetime.strptime(row["iminu"], "%Y%m%d%H%M%S")
            local = stamp.replace(tzinfo=timezone.utc).astimezone(ET)
            minute = local.hour * 60 + local.minute
            if minute not in EXPECTED:
                continue
            key = local.date().isoformat()
            if minute in days[key]:
                days[key][minute] = None
                continue
            try:
                bar = tuple(float(row[k]) for k in ("popn", "phgh", "plow", "pcls"))
                valid = all(math.isfinite(x) and x > 0 for x in bar)
                valid &= bar[1] >= max(bar[0], bar[3]) and bar[2] <= min(bar[0], bar[3])
                if with_volume:
                    volume = float(row["pvol"])
                    valid &= math.isfinite(volume) and volume >= 0
                    bar += (volume,)
                days[key][minute] = bar if valid else None
            except (ValueError, KeyError):
                days[key][minute] = None
    complete = {d: [bars[m] for m in EXPECTED] for d, bars in days.items()
                if len(bars) == 390 and all(bars[m] is not None for m in EXPECTED)}
    return dict(sorted(complete.items())), len(days) - len(complete)


def signal(bars):
    """First completed 5-minute close above first 15-minute range high."""
    range_high = max(b[1] for b in bars[:15])
    range_low = min(b[2] for b in bars[:15])
    for end in range(19, 90, 5):  # 09:50 through 11:00 ET; bar start index
        if bars[end][3] > range_high:
            entry_i = end + 1  # decision after the completed bar; next minute open
            entry = bars[entry_i][0]
            stop = (range_high + range_low) / 2
            if entry <= stop:
                return None
            return {"entry_index": entry_i, "entry": entry, "stop": stop,
                    "target": entry + (entry - stop), "range_high": range_high,
                    "range_low": range_low}
    return None


def exit_trade(bars, plan):
    stop, target = plan["stop"], plan["target"]
    for i in range(plan["entry_index"], 385):
        opn, high, low, _close = bars[i][:4]
        # Stop first if both levels occur within a minute; gap sells at open.
        if opn <= stop or low <= stop:
            return {"exit_index": i, "exit": min(opn, stop), "outcome": "stop"}
        if opn >= target or high >= target:
            return {"exit_index": i, "exit": target, "outcome": "target"}
    return {"exit_index": 385, "exit": bars[385][0], "outcome": "flat"}


def price_pnl(plan, exit_result, qty, bps, fee_per_side):
    entry = plan["entry"] * (1 + bps / 10_000)
    exit_price = exit_result["exit"] * (1 - bps / 10_000)
    return round(qty * (exit_price - entry) - 2 * fee_per_side, 6)


def session_bootstrap_mean(days, subset, bps, *, samples=2000):
    """Uncertainty of mean net P&L per session, including zero-trade days."""
    if not days:
        return None
    by_day = {t["date"]: t["pnl"][str(bps)] for t in subset}
    daily = [by_day.get(day, 0.0) for day in days]
    rng = random.Random(19)
    means = sorted(sum(rng.choices(daily, k=len(daily))) / len(daily)
                   for _ in range(samples))
    return [round(means[int(.025 * samples)], 3),
            round(means[int(.975 * samples)], 3)]


def replay_days(path: Path, days, excluded, *, initial_cash=5000.0, max_loss=50.0,
        bps_levels=(0, 5, 10, 20), fee_per_side=1.0, holdout="2026-01-01"):
    trades = []
    for date, bars in days.items():
        plan = signal(bars)
        if not plan:
            continue
        outcome = exit_trade(bars, plan)
        risk_share = plan["entry"] - plan["stop"]
        qty = min(math.floor((max_loss - 2 * fee_per_side) /
                             (risk_share + 2 * plan["entry"] * 5 / 10_000)),
                  math.floor((initial_cash - fee_per_side) /
                             (plan["entry"] * (1 + 5 / 10_000))))
        if qty < 1:
            continue
        trade = {"date": date, "entry_at_et": "%02d:%02d" %
                 divmod(570 + plan["entry_index"], 60),
                 "exit_at_et": "%02d:%02d" % divmod(570 + outcome["exit_index"], 60),
                 "entry": round(plan["entry"], 4), "stop": round(plan["stop"], 4),
                 "target": round(plan["target"], 4), "exit": round(outcome["exit"], 4),
                 "outcome": outcome["outcome"], "shares": qty,
                 "cohort": "holdout" if date >= holdout else "development"}
        trade["pnl"] = {str(bps): price_pnl(plan, outcome, qty, bps,
                                           0 if bps == 0 else fee_per_side)
                        for bps in bps_levels}
        trades.append(trade)

    summaries = {}
    for cohort in ("development", "holdout", "all"):
        subset = [t for t in trades if cohort == "all" or t["cohort"] == cohort]
        relevant_days = [d for d in days if cohort == "all" or
                         (d >= holdout) == (cohort == "holdout")]
        summaries[cohort] = {"sessions": len(relevant_days), "trades": len(subset),
                             "targets": sum(t["outcome"] == "target" for t in subset),
                             "stops": sum(t["outcome"] == "stop" for t in subset),
                             "flats": sum(t["outcome"] == "flat" for t in subset),
                             "by_cost_bps_per_side": {str(b): {
                                 "net_pnl": round(sum(t["pnl"][str(b)] for t in subset), 2),
                                 "avg_pnl": round(sum(t["pnl"][str(b)] for t in subset) /
                                                  len(subset), 2) if subset else None,
                                 "mean_per_session_95ci": session_bootstrap_mean(
                                     relevant_days, subset, b),
                                 "wins": sum(t["pnl"][str(b)] > 0 for t in subset)}
                                 for b in bps_levels}}
    return {"input": path.as_posix(), "input_sha256": report_input_sha256(path),
            "sessions_complete": len(days), "sessions_excluded": excluded,
            "holdout_start": holdout, "initial_cash": initial_cash,
            "max_planned_loss_per_trade": max_loss, "fee_per_side": fee_per_side,
            "entry_rule": "first completed 5m close above first 15m high by 11:00 ET; next 1m open",
            "exit_rule": "range midpoint stop, 1R target, stop-first intraminute, flat 15:55 ET",
            "cost_note": "bps per side is assumed underlying spread/slippage; no options prices or broker fills",
            "summaries": summaries, "trades": trades}


def report_input_sha256(path):
    # The published SPY report identifies the original Windows CSV bytes.
    # Git normalized its newlines. Preserve the original identifier only if
    # reconstructing those bytes actually yields the published digest.
    blob = path.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    published = "3c9fae4a6d377ba405ac06b56f3ed7b93d061dc2696dd1fa60d51c11dd692048"
    if digest == "1e279248bf80fbd78df0893b54906f0f218ef863aa01b094cc7b16f4d0668249":
        original = hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest()
        if original == published:
            return original
    return digest


def run_symbols(paths, *, eligible_dates=None, **kwargs):
    reports = {}
    for symbol, path in paths.items():
        days, excluded = read_days(path, with_volume=eligible_dates is not None)
        if eligible_dates is not None:
            days = {d: bars for d, bars in days.items() if d in eligible_dates[symbol]}
        reports[symbol] = replay_days(path, days, excluded, **kwargs)
    return reports


def run(path: Path, **kwargs):
    return run_symbols({"SPY": path}, **kwargs)["SPY"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    ap.add_argument("--out", type=Path, default=Path("results/spy_orb.json"))
    args = ap.parse_args()
    report = run(args.csv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"summaries": report["summaries"],
                      "sessions_excluded": report["sessions_excluded"]}, indent=2))


if __name__ == "__main__":
    main()
