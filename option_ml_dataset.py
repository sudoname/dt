"""Point-in-time ML dataset from the acquired archive + execution simulator.

One row per (session day, planned contract). Every feature is computable at
plan signal_at from information that existed then:

- the ten frozen nn_forecast.FEATURES on the SPY session bars ending at the
  signal bar (signal_at is the close of bar `end`, so `end` = minutes from
  session open to signal_at, minus one);
- the plan direction and the contract's strike distance / days to expiry;
- pre-signal option bar closes (the acquisition fetched option bars from
  session open; a bar starting at t is known at t+60s, so bars with
  t+60s <= signal_at are decision-time facts). Option trade prints start AT
  the signal and are execution evidence, never features.

Seven prediction targets per row, all derived from the Phase 2 execution
simulator at base friction. Fill probability is NOT double-counted: targets
2-7 are conditional on fill (None otherwise), and the single unconditional
economic target is decision_value_usd (net if filled, $0 if the order was
submitted but missed or screened, None when evidence was insufficient).
A model may predict decision_value_usd directly OR the (filled,
net_usd_if_filled) decomposition -- never both multiplied together.

Cohorts follow profitability_protocol.json: train <= 2024-12-31,
validation <= 2025-12-31, holdout 2026-01-01+. Unresolved and no_evidence
rows are kept and counted, never silently dropped.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, timedelta
from pathlib import Path

from nn_forecast import FEATURES as SPY_FEATURES
from nn_forecast import _read_sessions, features
from option_execution_sim import FRICTIONS, _ts, load_day, simulate

FEATURE_NAMES = tuple(SPY_FEATURES) + (
    "direction_call", "strike_distance_bps", "abs_strike_distance_bps",
    "days_to_expiry", "presignal_bar_count", "presignal_premium_pct",
    "presignal_range_pct")

TARGET_NAMES = ("filled", "decision_value_usd", "net_usd_if_filled",
                "net_return_pct_if_filled", "profitable_if_filled",
                "take_profit_if_filled", "large_loss_if_filled")

LARGE_LOSS_RETURN = -0.25

_OCC = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")


def parse_occ(symbol):
    """(expiry date, right, strike dollars) from an OCC option symbol."""
    m = _OCC.match(symbol)
    if not m:
        raise ValueError(f"not an OCC option symbol: {symbol}")
    yy, mm, dd = int(m.group(2)[:2]), int(m.group(2)[2:4]), int(m.group(2)[4:])
    return date(2000 + yy, mm, dd), m.group(3), int(m.group(4)) / 1000.0


def cohort(day):
    return ("train" if day <= "2024-12-31" else
            "validation" if day <= "2025-12-31" else "holdout")


def signal_bar_index(plan):
    """Index of the bar whose close is the signal (known at signal_at)."""
    minutes = (_ts(plan["signal_at"])
               - _ts(plan["session_open_utc"])).total_seconds() / 60
    return int(minutes) - 1


def presignal_option_features(option_bars, signal_at, spot):
    """(count, premium_pct, range_pct) from bars fully closed by signal_at."""
    closes = [b["c"] for b in option_bars
              if b["t"] + timedelta(seconds=60) <= signal_at]
    if not closes:
        return 0, 0.0, 0.0
    last = closes[-1]
    return (len(closes), 100.0 * last / spot,
            (max(closes) - min(closes)) / last if last > 0 else 0.0)


def contract_features(symbol, plan, spy_bars, option_bars):
    """Full point-in-time feature vector for one planned contract."""
    import math
    end = signal_bar_index(plan)
    spy = features(spy_bars, end)
    expiry, _right, strike = parse_occ(symbol)
    spot = float(plan["spot"])
    distance = 10000 * math.log(strike / spot)
    count, premium, spread = presignal_option_features(
        option_bars, _ts(plan["signal_at"]), spot)
    row = spy + [1.0 if plan["direction"] == "call" else 0.0,
                 distance, abs(distance),
                 float((expiry - date.fromisoformat(plan["day"])).days),
                 float(count), premium, spread]
    assert len(row) == len(FEATURE_NAMES)
    return row


def targets_from_outcome(outcome):
    """The seven targets from one base-friction simulation outcome."""
    state = outcome["state"]
    if state in ("unresolved", "no_evidence"):
        return {name: None for name in TARGET_NAMES}
    if state in ("missed_fill", "abstain"):
        return {"filled": 0, "decision_value_usd": 0.0,
                **{name: None for name in TARGET_NAMES[2:]}}
    net = outcome["modeled_after_assumed_cost_dollars"]
    ret = net / (100 * outcome["entry_limit"])
    return {"filled": 1, "decision_value_usd": net,
            "net_usd_if_filled": net,
            "net_return_pct_if_filled": round(ret, 6),
            "profitable_if_filled": int(net > 0),
            "take_profit_if_filled": int(outcome["exit_reason"]
                                         == "take_profit"),
            "large_loss_if_filled": int(ret <= LARGE_LOSS_RETURN)}


def build_day(day_dir, spy_bars, *, frictions=FRICTIONS):
    """All contract rows for one acquired day; outcomes at every friction."""
    plan, bars, trades = load_day(day_dir)
    rows = []
    for symbol in plan["contracts"]:
        values = contract_features(symbol, plan, spy_bars,
                                   bars.get(symbol) or [])
        outcomes = {f: simulate(plan, bars, trades, symbol, friction=f)
                    for f in frictions}
        base = outcomes[frictions[0]]
        value_by_friction = {}
        for f, o in outcomes.items():
            value_by_friction[str(f)] = (
                o["modeled_after_assumed_cost_dollars"]
                if o["state"] == "filled" else
                0.0 if o["state"] in ("missed_fill", "abstain") else None)
        rows.append({"day": plan["day"], "symbol": symbol,
                     "cohort": cohort(plan["day"]),
                     "direction": plan["direction"], "spot": plan["spot"],
                     "signal_at": plan["signal_at"],
                     "features": [round(v, 6) for v in values],
                     "state": base["state"],
                     "reason": base.get("reason") or base.get("exit_reason"),
                     "entry_limit": base.get("entry_limit"),
                     "targets": targets_from_outcome(base),
                     "decision_value_usd_by_friction": value_by_friction})
    return rows


def run(archive, spy_csvs, out_path, *, frictions=FRICTIONS, log=print):
    """Build the dataset over the whole archive; account for every day."""
    archive = Path(archive)
    sessions = {}
    for csv_path in spy_csvs:
        sessions.update(_read_sessions(csv_path))
    state = json.loads((archive / "state.json").read_text())
    rows, day_status, missing_session = [], {}, []
    for day in sorted(state["tasks"]):
        status = state["tasks"][day]["status"]
        day_status[status] = day_status.get(status, 0) + 1
        if status != "done":
            continue
        if day not in sessions:
            missing_session.append(day)
            continue
        rows.extend(build_day(archive / "options" / day, sessions[day],
                              frictions=frictions))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    tmp.replace(out_path)
    counts = {}
    for row in rows:
        key = f"{row['cohort']}:{row['state']}"
        counts[key] = counts.get(key, 0) + 1
    summary = {"days": day_status,
               "days_missing_spy_session": missing_session,
               "rows": len(rows), "features": list(FEATURE_NAMES),
               "targets": list(TARGET_NAMES),
               "by_cohort_state": dict(sorted(counts.items())),
               "out": str(out_path)}
    log(json.dumps(summary, indent=2))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path,
                        default=Path("archives/options_historical"))
    parser.add_argument("--spy-csv", type=Path, action="append",
                        help="SPY minute CSV(s); defaults to the frozen "
                             "dataset plus the extension when present")
    parser.add_argument("--out", type=Path,
                        default=Path("results/private/ml_dataset.jsonl"))
    args = parser.parse_args(argv)
    csvs = args.spy_csv or [p for p in (Path("data/spy_1min.csv"),
                                        Path("data/spy_1min_extension.csv"))
                            if p.is_file()]
    run(args.archive, csvs, args.out)


if __name__ == "__main__":
    main()
