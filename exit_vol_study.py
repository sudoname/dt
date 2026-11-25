"""Exit-policy and realized-volatility research on the frozen SPY minute CSV.

Attacks the economics of the first ORB breakout instead of its direction:
measures MFE/MAE after the breakout, searches a stop/target/horizon grid on
train+validation only, and scores the single chosen policy once on holdout.
Everything is an underlying return proxy net of an assumed cost, never option
P&L. Promotion stays blocked; the frozen forward protocol is untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from gap_study import _quantiles, split_cohorts
from nn_forecast import _read_sessions

SCHEMA = "dt-exit-vol-study-v1"
TARGETS_BPS = (None, 10.0, 20.0, 30.0, 50.0, 80.0)
STOPS_BPS = (None, 10.0, 20.0, 30.0, 50.0)
HORIZONS_MIN = (15, 30, 60, 120, None)  # None = hold to the session close
DIAG_HORIZONS = (15, 30, 60, 120, None)
COST_SENSITIVITY_BPS = (10.0, 20.0, 50.0)


def breakout_events(sessions):
    """One first-breakout event per session, identical to breakout_benchmark.

    Opening range is the first 15 minutes; the break is probed every 5 minutes
    from minute 19 to 85 on closes. Returns the full forward bar path so exit
    policies can be simulated to the session close.
    """
    events = []
    for day, bars in sorted(sessions.items()):
        high = max(bar["h"] for bar in bars[:15])
        low = min(bar["l"] for bar in bars[:15])
        end = next((i for i in range(19, 90, 5)
                    if bars[i]["c"] > high or bars[i]["c"] < low), None)
        if end is None:
            continue
        entry = float(bars[end]["c"])
        if entry <= 0:
            continue
        events.append({"day": day, "end": end, "entry": entry,
                       "sign": 1.0 if bars[end]["c"] > high else -1.0,
                       "bars": bars})
    return events


def _signed_bps(price, entry, sign):
    return 10000 * math.log(price / entry) * sign


def simulate_exit(event, *, target_bps=None, stop_bps=None, horizon=None):
    """Gross signed bps for one event under a stop/target/horizon policy.

    Walks forward bars; when a bar's range touches both the stop and the
    target, the stop is assumed to fill first (conservative). Otherwise the
    position exits at the close of the horizon bar or the session close.
    """
    bars, end, entry, sign = (event["bars"], event["end"], event["entry"],
                              event["sign"])
    last = len(bars) - 1 if horizon is None else min(end + horizon,
                                                     len(bars) - 1)
    for index in range(end + 1, last + 1):
        bar = bars[index]
        favorable = _signed_bps(bar["h"] if sign > 0 else bar["l"], entry, sign)
        adverse = _signed_bps(bar["l"] if sign > 0 else bar["h"], entry, sign)
        if stop_bps is not None and adverse <= -stop_bps:
            return -stop_bps
        if target_bps is not None and favorable >= target_bps:
            return target_bps
    return _signed_bps(float(bars[last]["c"]), entry, sign)


def excursions(event, horizon=None):
    """Signed (MFE, MAE) bps over the horizon, from intrabar highs/lows."""
    bars, end, entry, sign = (event["bars"], event["end"], event["entry"],
                              event["sign"])
    last = len(bars) - 1 if horizon is None else min(end + horizon,
                                                     len(bars) - 1)
    mfe = 0.0
    mae = 0.0
    for index in range(end + 1, last + 1):
        bar = bars[index]
        mfe = max(mfe, _signed_bps(bar["h"] if sign > 0 else bar["l"],
                                   entry, sign))
        mae = min(mae, _signed_bps(bar["l"] if sign > 0 else bar["h"],
                                   entry, sign))
    return mfe, mae


def realized_vol(event):
    """Per-minute realized variance (bps^2) before and after the break, plus
    the share of post-break path length that survives as net 60-minute drift."""
    bars, end = event["bars"], event["end"]

    def per_minute(start, stop):
        total = 0.0
        count = 0
        for index in range(start, stop + 1):
            prior = float(bars[index - 1]["c"])
            if prior <= 0:
                continue
            step = 10000 * math.log(float(bars[index]["c"]) / prior)
            total += step * step
            count += 1
        return total / count if count else None

    out = {"pre_rv_per_min": per_minute(1, end),
           "post30_rv_per_min": per_minute(end + 1,
                                           min(end + 30, len(bars) - 1)),
           "post60_rv_per_min": per_minute(end + 1,
                                           min(end + 60, len(bars) - 1))}
    last = min(end + 60, len(bars) - 1)
    path = 0.0
    for index in range(end + 1, last + 1):
        path += abs(10000 * math.log(float(bars[index]["c"]) /
                                     float(bars[index - 1]["c"])))
    net = abs(10000 * math.log(float(bars[last]["c"]) / event["entry"]))
    out["drift_share_60"] = net / path if path else None
    return out


def _policy_name(target, stop, horizon):
    return "t%s_s%s_h%s" % (
        "none" if target is None else f"{target:g}",
        "none" if stop is None else f"{stop:g}",
        "close" if horizon is None else str(horizon))


def policy_grid():
    return [{"target_bps": target, "stop_bps": stop, "horizon": horizon,
             "name": _policy_name(target, stop, horizon)}
            for target in TARGETS_BPS for stop in STOPS_BPS
            for horizon in HORIZONS_MIN]


def _stats(grosses, cost_bps):
    nets = [gross - cost_bps for gross in grosses]
    wins = sum(net > 0 for net in nets)
    return {"trades": len(nets),
            "gross_mean_bps": (sum(grosses) / len(grosses)) if grosses else None,
            "net_mean_bps": (sum(nets) / len(nets)) if nets else None,
            "net_total_bps": sum(nets),
            "win_rate": wins / len(nets) if nets else None}


def evaluate_policy(policy, cohorts, cost_bps):
    out = {}
    for name, events in cohorts.items():
        grosses = [simulate_exit(event, target_bps=policy["target_bps"],
                                 stop_bps=policy["stop_bps"],
                                 horizon=policy["horizon"])
                   for event in events]
        out[name] = _stats(grosses, cost_bps)
    return out


def select_policy(cohorts, cost_bps):
    """Grid-search on train+validation only; holdout is never touched here.

    A candidate must have positive mean net on BOTH cohorts; the winner
    maximises the worse of the two means (maximin). Returns the ranked
    candidate list and the chosen policy (or None).
    """
    insample = {name: cohorts[name] for name in ("train", "validation")}
    ranked = []
    for policy in policy_grid():
        scores = evaluate_policy(policy, insample, cost_bps)
        worse = min(scores["train"]["net_mean_bps"],
                    scores["validation"]["net_mean_bps"])
        ranked.append({"policy": policy, "scores": scores,
                       "maximin_net_mean_bps": worse})
    ranked.sort(key=lambda row: -row["maximin_net_mean_bps"])
    chosen = next((row for row in ranked
                   if row["scores"]["train"]["net_mean_bps"] > 0 and
                   row["scores"]["validation"]["net_mean_bps"] > 0), None)
    return ranked, chosen


def excursion_diagnostics(cohorts):
    """MFE/MAE quartiles per horizon on train+validation only."""
    out = {}
    for name in ("train", "validation"):
        events = cohorts[name]
        horizons = {}
        for horizon in DIAG_HORIZONS:
            pairs = [excursions(event, horizon) for event in events]
            horizons["close" if horizon is None else str(horizon)] = {
                "mfe_bps_quartiles": _quantiles([p[0] for p in pairs]),
                "mae_bps_quartiles": _quantiles([p[1] for p in pairs]),
            }
        out[name] = {"sessions": len(events), "horizons": horizons}
    return out


def vol_diagnostics(cohorts):
    """Pre- vs post-break realized vol on train+validation only."""
    out = {}
    for name in ("train", "validation"):
        rows = [realized_vol(event) for event in cohorts[name]]
        section = {"sessions": len(rows)}
        for key in ("pre_rv_per_min", "post30_rv_per_min",
                    "post60_rv_per_min", "drift_share_60"):
            values = [row[key] for row in rows if row[key] is not None]
            section[key + "_quartiles"] = _quantiles(values)
        ratios = [row["post60_rv_per_min"] / row["pre_rv_per_min"]
                  for row in rows
                  if row["pre_rv_per_min"] and row["post60_rv_per_min"]]
        section["post60_over_pre_ratio_quartiles"] = _quantiles(ratios)
        section["post60_over_pre_ratio_gt1_share"] = (
            sum(ratio > 1 for ratio in ratios) / len(ratios))
        out[name] = section
    return out


def build_report(sessions, *, cost_bps=10.0, now=None, source_sha256=None,
                 top_candidates=5):
    events = breakout_events(sessions)
    cohorts = split_cohorts(events)
    ranked, chosen = select_policy(cohorts, cost_bps)
    report = {
        "schema": SCHEMA,
        "generated_at_utc": (now or datetime.now(timezone.utc)).isoformat(),
        "evidence": "SPY minute bars only; underlying return proxy net of an assumed cost, never option P&L",
        "source_sha256": source_sha256,
        "cost_bps": cost_bps,
        "cohorts": {name: {"sessions": len(values),
                           "first": values[0]["day"],
                           "last": values[-1]["day"]}
                    for name, values in cohorts.items()},
        "baseline_policy": {
            "policy": {"target_bps": None, "stop_bps": None, "horizon": 60,
                       "name": _policy_name(None, None, 60)},
            "scores": evaluate_policy({"target_bps": None, "stop_bps": None,
                                       "horizon": 60}, cohorts, cost_bps),
        },
        "excursions": excursion_diagnostics(cohorts),
        "realized_vol": vol_diagnostics(cohorts),
        "grid": {"policies": len(policy_grid()),
                 "selection": "positive mean net on train AND validation; maximin of the two means",
                 "top_candidates": [
                     {"policy": row["policy"],
                      "maximin_net_mean_bps": row["maximin_net_mean_bps"],
                      "train": row["scores"]["train"],
                      "validation": row["scores"]["validation"]}
                     for row in ranked[:top_candidates]]},
        "holdout_protocol": "holdout simulated once, only for the single chosen policy",
        "promotion": "blocked; research study only, frozen forward protocol unchanged",
    }
    if chosen is None:
        report["chosen_policy"] = None
        report["conclusion"] = "no stop/target/horizon policy clears the cost on both in-sample cohorts; holdout untouched"
    else:
        policy = chosen["policy"]
        grosses = [simulate_exit(event, target_bps=policy["target_bps"],
                                 stop_bps=policy["stop_bps"],
                                 horizon=policy["horizon"])
                   for event in cohorts["holdout"]]
        report["chosen_policy"] = {
            "policy": policy,
            "train": chosen["scores"]["train"],
            "validation": chosen["scores"]["validation"],
            "holdout": _stats(grosses, cost_bps),
            "holdout_cost_sensitivity": {
                f"{cost:g}_bps": _stats(grosses, cost)
                for cost in COST_SENSITIVITY_BPS},
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/exit_vol_study.json"))
    parser.add_argument("--cost-bps", type=float, default=10.0,
                        help="Round-trip SPY proxy cost; never an option cost")
    args = parser.parse_args(argv)
    report = build_report(
        _read_sessions(args.csv), cost_bps=args.cost_bps,
        source_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8",
                   newline="\n")
    tmp.replace(args.out)
    summary = {"baseline_holdout": report["baseline_policy"]["scores"]["holdout"],
               "top_candidates": report["grid"]["top_candidates"][:3],
               "chosen_policy": report["chosen_policy"],
               "conclusion": report.get("conclusion")}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
