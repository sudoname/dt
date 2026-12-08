"""Unified historical option execution simulator. Never a broker fill.

Extends option_replay.py's conservative limit-entry / bid-exit semantics to
the acquired historical evidence (archives/options_historical), where no
NBBO history exists on this entitlement: entries are evidenced by tick trade
prints (a print at p implies an ask near p + half_spread), and exits are
marked from 1-minute bar closes under an explicitly assumed spread.

The assumed spread is MEASURED, not invented: 36,454 fresh live NBBO quotes
captured by option_capture on the same contract-universe rule show a mean
relative spread of 1.40% (median 0.92%) with a $0.02 absolute floor. The
friction scenarios required by the study design scale that base by
1x / 1.25x / 1.5x / 2x.

Every simulated opportunity resolves to exactly one of five classes --
filled, missed_fill, abstain, unresolved, no_evidence -- and losers, missed
fills and unresolved paths are always reported, never dropped. Decisions use
only information available at decision time: the entry reference is the
first print at/after the signal, and an exit decision on a bar is taken at
that bar's close time.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Measured from live capture NBBO evidence (see module docstring).
BASE_REL_SPREAD = 0.0140
SPREAD_FLOOR = 0.02
FRICTIONS = (1.0, 1.25, 1.5, 2.0)

_FRACTION = re.compile(r"\.(\d{6})\d+")


def _ts(text):
    """Parse an RFC3339 timestamp, tolerating Z and nanosecond fractions."""
    return datetime.fromisoformat(
        _FRACTION.sub(lambda m: "." + m.group(1), str(text))
        .replace("Z", "+00:00"))


def assumed_spread(price, friction):
    """Full assumed dollar spread at a given option price."""
    return friction * max(SPREAD_FLOOR, BASE_REL_SPREAD * price)


def load_day(day_dir):
    """Read one acquired day: plan dict, bars and trades keyed by symbol."""
    day_dir = Path(day_dir)
    plan = json.loads((day_dir / "plan.json").read_text())
    bars, trades = {}, {}
    with (day_dir / "bars.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            bars.setdefault(row["symbol"], []).append(
                {"t": _ts(row["t"]), "c": float(row["c"])})
    with (day_dir / "trades.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            trades.setdefault(row["symbol"], []).append(
                {"t": _ts(row["t"]), "p": float(row["p"])})
    return plan, bars, trades


def simulate(plan, bars, trades, symbol, *, friction=1.0, entry_buffer=.02,
             entry_order_age=90, max_premium=2000, max_spread_ratio=.20,
             exit_slippage=.02, roundtrip_fee=1.0, max_bar_gap=600,
             close_tolerance=600):
    """One contract, one friction scenario; mirrors replay()'s decision ladder.

    max_premium defaults to the live PAPER_MAX_PREMIUM ($2000); exit
    slippage scales with friction alongside the assumed spread.
    """
    out = {"symbol": symbol, "friction": friction}
    prints = trades.get(symbol) or []
    marks = bars.get(symbol) or []
    if not prints and not marks:
        return {**out, "state": "no_evidence", "reason": "never_traded"}
    signal_at = _ts(plan["signal_at"])
    prints = [p for p in prints if p["t"] >= signal_at]
    if not prints:
        return {**out, "state": "unresolved",
                "reason": "entry_evidence_missing"}
    first = prints[0]
    half = assumed_spread(first["p"], friction) / 2
    ask0 = first["p"] + half
    if 2 * half / ask0 > max_spread_ratio:
        return {**out, "state": "abstain", "reason": "entry_spread_blocked"}
    limit = round(ask0 + min(entry_buffer, ask0 * .05) + 1e-9, 2)
    if 100 * limit > max_premium:
        return {**out, "state": "abstain", "reason": "entry_premium_blocked",
                "entry_limit": limit}
    window_end = first["t"] + timedelta(seconds=entry_order_age)
    later = [p for p in prints[1:] if p["t"] <= window_end]
    if not later:
        return {**out, "state": "unresolved", "reason": "entry_evidence_thin",
                "entry_limit": limit}
    fill = next((p for p in later
                 if p["p"] + assumed_spread(p["p"], friction) / 2 <= limit),
                None)
    if fill is None:
        return {**out, "state": "missed_fill", "entry_limit": limit,
                "modeled_after_assumed_cost_dollars": 0.0}
    # Exits walk bar CLOSES; the close of the bar starting at t is known at
    # t + 60s, so only bars whose close time is after the fill participate.
    filled_at = fill["t"]
    path = [b for b in marks if b["t"] + timedelta(seconds=60) > filled_at]
    close_at = _ts(plan["session_close_utc"])
    peak, stop, previous = 0.0, .75 * limit, filled_at
    for i, b in enumerate(path):
        at = b["t"] + timedelta(seconds=60)
        if (at - previous).total_seconds() > max_bar_gap:
            return {**out, "state": "unresolved",
                    "reason": "exit_evidence_gap", "entry_limit": limit}
        previous = at
        bid = max(0.0, b["c"] - assumed_spread(b["c"], friction) / 2)
        peak = max(peak, bid)
        if peak >= 1.10 * limit:
            trail = .10 if peak >= 1.20 * limit else .20
            stop = max(stop, peak * (1 - trail))
        reason = ("trailing_stop" if bid <= stop else
                  "take_profit" if bid >= 1.50 * limit else None)
        if reason is None and i == len(path) - 1 and \
                (close_at - at).total_seconds() <= close_tolerance:
            reason = "end_of_day"
        if reason:
            exit_proxy = max(0.0, bid - exit_slippage * friction)
            return {**out, "state": "filled", "exit_reason": reason,
                    "entry_limit": limit,
                    "entry_at": filled_at.isoformat()
                    .replace("+00:00", "Z"),
                    "exit_bid_proxy": round(bid, 4),
                    "exit_at": at.isoformat().replace("+00:00", "Z"),
                    "modeled_after_assumed_cost_dollars": round(
                        100 * (exit_proxy - limit) - roundtrip_fee, 2),
                    "assumptions": {
                        "entry": "print+half_spread<=limit proxy; worst "
                                 "entry at limit; no queue priority",
                        "spread_model": "friction*max($0.02, 1.40%*price), "
                                        "measured from live NBBO capture",
                        "exit_slippage_per_contract": exit_slippage * friction,
                        "roundtrip_fee_dollars": roundtrip_fee}}
    return {**out, "state": "unresolved", "reason": "exit_window_not_captured",
            "entry_limit": limit}


def simulate_day(day_dir, *, frictions=FRICTIONS, **params):
    """Simulate every planned contract under every friction scenario."""
    plan, bars, trades = load_day(day_dir)
    return [{"day": plan["day"], "direction": plan["direction"],
             "spot": plan["spot"],
             **simulate(plan, bars, trades, symbol, friction=f, **params)}
            for symbol in plan["contracts"] for f in frictions]


def run(archive, out_path, *, frictions=FRICTIONS, log=print):
    """Simulate the whole acquired archive; write JSONL + summary. No drops:
    the summary accounts for every day in state.json, including days the
    acquisition itself classified as no_signal or calendar_edge."""
    archive = Path(archive)
    state = json.loads((archive / "state.json").read_text())
    days = sorted(state["tasks"])
    rows, day_status = [], {}
    for day in days:
        status = state["tasks"][day]["status"]
        day_status[status] = day_status.get(status, 0) + 1
        if status != "done":
            continue
        rows.extend(simulate_day(archive / "options" / day,
                                 frictions=frictions))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    tmp.replace(out_path)
    states = {}
    for row in rows:
        key = (row["friction"], row["state"])
        states[key] = states.get(key, 0) + 1
    summary = {"days": day_status, "simulations": len(rows),
               "by_friction_state": {f"{f}:{s}": n for (f, s), n
                                     in sorted(states.items())},
               "out": str(out_path)}
    log(json.dumps(summary, indent=2))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path,
                        default=Path("archives/options_historical"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/private/execution_sim.jsonl"))
    args = parser.parse_args(argv)
    run(args.archive, args.out)


if __name__ == "__main__":
    main()
