"""Paired intraday band study on the lab's frozen SPY shares. See studies/intraday_bands.md."""
import argparse
import csv
import hashlib
import json
import math
import random
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean

from spy_orb import ET, read_days, session_bootstrap_mean

ROOT = Path(__file__).resolve().parent
START, END = "2024-03-11", "2026-03-13"
ARMS = ("fixed_atr", "time_of_day")
COSTS = (0, 5, 10, 20)
CAPITAL, PRIMARY, LOOKBACK = 5000.0, 5, 14
CHECKS = tuple(range(30, 361, 30))  # indices of next minute opens, ET
FLAT = 385  # 15:55 open
EARLY = {"2024-07-03", "2024-11-29", "2024-12-24",
         "2025-07-03", "2025-11-28", "2025-12-24"}


def previous_closes(path):
    """Use the immediately preceding observed session, including shortened days."""
    closes = {}
    seen = set()
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            utc = datetime.strptime(row["iminu"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            local = utc.astimezone(ET)
            day = local.date().isoformat()
            end_hour = 12 if day in EARLY else 15
            if not (START <= day <= END and (9, 30) <= (local.hour, local.minute) <= (end_hour, 59)):
                continue
            closes.setdefault(day, None)
            if (local.hour, local.minute) != (end_hour, 59):
                continue
            try:
                price = float(row["pcls"])
            except (TypeError, ValueError):
                price = math.nan
            closes[day] = price if day not in seen and math.isfinite(price) and price > 0 else None
            seen.add(day)
    dates = sorted(closes)
    return {today: closes[yesterday] for yesterday, today in zip(dates, dates[1:])}


def thresholds(arm, opening, prior_close, atr, move):
    if arm == "fixed_atr":
        width = 0.4 * atr
        return opening - width, opening + width
    if arm != "time_of_day":
        raise ValueError(f"unknown arm {arm}")
    return min(opening, prior_close) * (1 - move), max(opening, prior_close) * (1 + move)


def clock(index):
    hour, minute = divmod(570 + index, 60)
    return f"{hour:02d}:{minute:02d}"


def session_vwap(bars):
    result = []
    dollars = volume = 0.0
    for _, high, low, close, size in bars:
        dollars += (high + low + close) / 3 * size
        volume += size
        result.append(dollars / volume if volume else None)
    return result


def replay_day(day, arm, bars, vwap, bounds):
    trades = []
    side = 0
    entry_index = None
    for fill_index in range(1, FLAT + 1):
        signal_index = fill_index - 1
        close, weighted = bars[signal_index][3], vwap[signal_index]
        fill = bars[fill_index][0]
        if side:
            stop = weighted is not None and side * (close - weighted) < 0
            if stop or fill_index == FLAT:
                entry = bars[entry_index][0]
                shares = CAPITAL / entry
                trades.append({
                    "arm": arm, "date": day, "side": "long" if side == 1 else "short",
                    "entry_et": clock(entry_index), "exit_et": clock(fill_index),
                    "entry": entry, "exit": fill, "shares": shares,
                    "reason": "time" if fill_index == FLAT else "vwap",
                    "gross": side * shares * (fill - entry),
                    "turnover": shares * (entry + fill),
                })
                side = 0
            continue
        if fill_index not in bounds or weighted is None:
            continue
        low, high = bounds[fill_index]
        if close > high:
            side = 1
        elif close < low:
            side = -1
        if side:
            entry_index = fill_index
    return trades


def simulate(days, previous):
    moves = deque(maxlen=LOOKBACK)
    seed = []
    atr = None
    eligible, trades = [], []
    for day, bars in sorted(days.items()):
        opening = bars[0][0]
        previous_close = previous.get(day)
        if previous_close is None and (moves or seed or atr is not None):
            # An unobserved close breaks true-range continuity. Warm both arms up again.
            moves.clear()
            seed = []
            atr = None
        if len(moves) == LOOKBACK and atr is not None and previous_close is not None:
            eligible.append(day)
            weighted = session_vwap(bars)
            typical_moves = {i: fmean(prior[i] for prior in moves) for i in CHECKS}
            for arm in ARMS:
                bounds = {i: thresholds(arm, opening, previous_close, atr, typical_moves[i])
                          for i in CHECKS}
                trades.extend(replay_day(day, arm, bars, weighted, bounds))

        # Update state only after both arms have consumed the full previous history.
        high, low = max(b[1] for b in bars), min(b[2] for b in bars)
        ref = opening if previous_close is None else previous_close
        true_range = max(high, ref) - min(low, ref)
        if atr is None:
            seed.append(true_range)
            if len(seed) == LOOKBACK:
                atr = fmean(seed)
        else:
            atr += (true_range - atr) / LOOKBACK
        moves.append({i: abs(bars[i - 1][3] / opening - 1) for i in CHECKS})
    return eligible, trades


def net(trade, bps):
    return trade["gross"] - trade["turnover"] * bps / 10000 - (2.0 if bps else 0.0)


def split(day):
    return "train" if day < "2025-01-01" else "validation" if day < "2026-01-01" else "holdout"


def daily_totals(dates, trades, bps):
    values = dict.fromkeys(dates, 0.0)
    for trade in trades:
        values[trade["date"]] += net(trade, bps)
    return values


def interval(values):
    # The lab helper expects one observation per date, not one per trade.
    rows = [{"date": day, "pnl": {str(PRIMARY): pnl}} for day, pnl in values.items()]
    return session_bootstrap_mean(list(values), rows, PRIMARY)


def probability(values, *, two_sided=False):
    if not values:
        return None
    mean = fmean(values)
    centered = [v - mean for v in values]
    rng = random.Random(19)
    hits = 0
    for _ in range(2000):
        draw = fmean(rng.choices(centered, k=len(centered)))
        hits += abs(draw) >= abs(mean) if two_sided else draw >= mean
    raw = (hits + 1) / 2001
    return {"raw": round(raw, 5), "bonferroni_3": round(min(1.0, 3 * raw), 5)}


def summarize(dates, trades, cohort):
    dates = [d for d in dates if split(d) == cohort]
    output, daily = {"sessions": len(dates)}, {}
    for arm in ARMS:
        subset = [t for t in trades if t["arm"] == arm and split(t["date"]) == cohort]
        values = daily_totals(dates, subset, PRIMARY)
        daily[arm] = values
        total = sum(values.values())
        turnover = sum(t["turnover"] for t in subset)
        output[arm] = {
            "trades": len(subset), "active_days": len(set(t["date"] for t in subset)),
            "longs": sum(t["side"] == "long" for t in subset),
            "wins_at_5_bps": sum(net(t, PRIMARY) > 0 for t in subset),
            "net_by_bps": {str(b): round(sum(net(t, b) for t in subset), 2) for b in COSTS},
            "net_per_trade": round(total / len(subset), 3) if subset else None,
            "net_per_session": round(total / len(dates), 3) if dates else None,
            "ci95_per_session": interval(values),
            "break_even_bps_per_side_after_fees": round(10000 * (sum(t["gross"] for t in subset)
                                                      - 2 * len(subset)) / turnover, 3) if turnover else None,
        }
        if cohort == "holdout":
            output[arm]["p_positive"] = probability(list(values.values()))
    difference = {d: daily["time_of_day"][d] - daily["fixed_atr"][d] for d in dates}
    output["paired_difference"] = {
        "total": round(sum(difference.values()), 2),
        "per_session": round(fmean(difference.values()), 3) if dates else None,
        "ci95_per_session": interval(difference),
    }
    if cohort == "holdout":
        output["paired_difference"]["p_two_sided"] = probability(list(difference.values()), two_sided=True)
    return output


def run(path):
    days, excluded = read_days(path, with_volume=True)
    days = {d: bars for d, bars in days.items() if START <= d <= END}
    if not days:
        raise ValueError("no complete sessions in the frozen study window")
    eligible, trades = simulate(days, previous_closes(path))
    return {
        "symbol": "SPY", "asset": "shares", "first_session": min(days), "last_session": max(days),
        "csv_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "complete": len(days), "incomplete_in_input": excluded, "eligible": len(eligible),
        "cohorts": {c: summarize(eligible, trades, c) for c in ("train", "validation", "holdout")}
    }, trades


def write_ledger(path, trades):
    fields = ["arm", "date", "side", "entry_et", "exit_et", "entry", "exit", "shares",
              "reason", "gross", "turnover", "net_5_bps"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for trade in trades:
            row = dict(trade, net_5_bps=net(trade, PRIMARY))
            writer.writerow({k: round(v, 8) if isinstance(v, float) else v for k, v in row.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=ROOT / "data/spy_1min.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "results/research")
    args = parser.parse_args()
    report, ledger = run(args.csv)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "intraday_bands.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_ledger(args.out / "intraday_bands_trades.csv", ledger)
    print(json.dumps(report["cohorts"]["holdout"], indent=2))
