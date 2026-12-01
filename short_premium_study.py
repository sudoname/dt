"""Short-premium-at-the-break research on the frozen SPY minute CSV.

Tests the inverse of the long-option design: selling a defined-risk option
structure (straddle/strangle with protective wings) centered at the first ORB
breakout price and settling at the session close. Premium is MODEL-BASED: a
Bachelier value on log-returns using pre-break realized vol with zero variance
risk premium (real option IV usually exceeds subsequent realized vol, so this
understates what a seller would collect). Settlement is EMPIRICAL from the
actual close. All figures are an underlying-bps proxy net of a spread cost in
percent of traded premium, never measured option P&L. Policies are selected on
train+validation only; the holdout is scored once for the single chosen
policy. Promotion stays blocked; the frozen forward protocol is untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from exit_vol_study import breakout_events
from gap_study import _quantiles, split_cohorts
from nn_forecast import _read_sessions

SCHEMA = "dt-short-premium-study-v1"
WIDTHS_BPS = (0.0, 25.0, 50.0)   # short strikes at +-width from the break
WINGS_BPS = (75.0, 100.0)        # long protective strikes at +-wing
SPREAD_SENSITIVITY = (0.005, 0.01, 0.02)  # measured NBBO quartiles ~0.6/0.9/2.0%
IV_SENSITIVITY = (0.8, 1.0)      # sell 20% under model value / at model value


def _phi(z):
    return math.exp(-z * z / 2) / math.sqrt(2 * math.pi)


def _cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def leg_value(sigma, strike_bps):
    """Bachelier value in bps of one OTM leg at |log-distance| strike_bps.

    X ~ N(0, sigma^2); value = E[max(X - k, 0)], identical for the mirrored
    put by symmetry. sigma is the full-horizon vol in bps.
    """
    if sigma <= 0:
        return 0.0
    z = strike_bps / sigma
    return sigma * _phi(z) - strike_bps * (1 - _cdf(z))


def premium_event(event):
    """Pricing inputs plus the empirical settlement return for one breakout.

    Pre-break vol deliberately EXCLUDES the breakout bar itself: including
    that jump would inflate the modeled premium and flatter the seller.
    """
    bars, end = event["bars"], event["end"]
    total = 0.0
    count = 0
    for index in range(1, end):
        prior = float(bars[index - 1]["c"])
        if prior <= 0:
            continue
        step = 10000 * math.log(float(bars[index]["c"]) / prior)
        total += step * step
        count += 1
    minutes = len(bars) - 1 - end
    if not count or total <= 0 or minutes <= 0:
        return None
    return {"day": event["day"], "minutes": minutes,
            "sigma_bps": math.sqrt(total / count * minutes),
            "terminal_bps": 10000 * math.log(float(bars[-1]["c"]) /
                                             event["entry"])}


def simulate(info, *, width_bps, wing_bps, spread_pct=0.01, iv_factor=1.0):
    """Net bps for one short structure held to the session close.

    Collect 2 short legs at width, pay 2 long wings; owe the capped intrinsic
    at the close. Spread cost is charged on the full premium of all four legs
    at entry and on the intrinsic buy-back at the close.
    """
    sigma = info["sigma_bps"]
    sold = leg_value(sigma, width_bps)
    bought = leg_value(sigma, wing_bps)
    net_premium = 2 * (sold - bought) * iv_factor
    gross_legs = 2 * (sold + bought) * iv_factor
    move = abs(info["terminal_bps"])
    owed = max(move - width_bps, 0.0) - max(move - wing_bps, 0.0)
    return net_premium - owed - spread_pct * (gross_legs + owed)


def _policy_name(width, wing):
    return f"w{width:g}_wing{wing:g}"


def policy_grid():
    return [{"width_bps": width, "wing_bps": wing,
             "name": _policy_name(width, wing)}
            for width in WIDTHS_BPS for wing in WINGS_BPS]


def _stats(nets):
    wins = sum(net > 0 for net in nets)
    return {"trades": len(nets),
            "mean_bps": (sum(nets) / len(nets)) if nets else None,
            "total_bps": sum(nets),
            "win_rate": wins / len(nets) if nets else None}


def evaluate_policy(policy, cohorts, spread_pct):
    return {name: _stats([simulate(info, width_bps=policy["width_bps"],
                                   wing_bps=policy["wing_bps"],
                                   spread_pct=spread_pct)
                          for info in infos])
            for name, infos in cohorts.items()}


def select_policy(cohorts, spread_pct):
    """Maximin on train+validation only; holdout is never touched here."""
    insample = {name: cohorts[name] for name in ("train", "validation")}
    ranked = []
    for policy in policy_grid():
        scores = evaluate_policy(policy, insample, spread_pct)
        worse = min(scores["train"]["mean_bps"],
                    scores["validation"]["mean_bps"])
        ranked.append({"policy": policy, "scores": scores,
                       "maximin_mean_bps": worse})
    ranked.sort(key=lambda row: -row["maximin_mean_bps"])
    chosen = next((row for row in ranked
                   if row["scores"]["train"]["mean_bps"] > 0 and
                   row["scores"]["validation"]["mean_bps"] > 0), None)
    return ranked, chosen


def diagnostics(cohorts):
    """Vol-versus-settlement behaviour on train+validation only."""
    out = {}
    for name in ("train", "validation"):
        infos = cohorts[name]
        ratios = [abs(info["terminal_bps"]) / info["sigma_bps"]
                  for info in infos]
        out[name] = {
            "sessions": len(infos),
            "sigma_bps_quartiles": _quantiles([i["sigma_bps"] for i in infos]),
            "abs_terminal_over_sigma_quartiles": _quantiles(ratios),
            "model_expected_ratio_if_vol_continues": math.sqrt(2 / math.pi),
            "straddle_premium_bps_quartiles": _quantiles(
                [2 * leg_value(i["sigma_bps"], 0.0) for i in infos]),
            "breach_share": {f"{level:g}": (sum(abs(i["terminal_bps"]) > level
                                                for i in infos) / len(infos))
                             for level in (25.0, 50.0, 75.0, 100.0)},
        }
    return out


def build_report(sessions, *, spread_pct=0.01, now=None, source_sha256=None):
    events = breakout_events(sessions)
    infos = [info for info in map(premium_event, events) if info]
    cohorts = split_cohorts(infos)
    ranked, chosen = select_policy(cohorts, spread_pct)
    report = {
        "schema": SCHEMA,
        "generated_at_utc": (now or datetime.now(timezone.utc)).isoformat(),
        "evidence": "Bachelier premium from pre-break realized vol (zero variance risk premium), empirical settlement at the session close; underlying-bps proxy, never measured option P&L",
        "source_sha256": source_sha256,
        "spread_pct": spread_pct,
        "events": {"breakouts": len(events), "priced": len(infos),
                   "skipped_no_pre_vol": len(events) - len(infos)},
        "cohorts": {name: {"sessions": len(values),
                           "first": values[0]["day"],
                           "last": values[-1]["day"]}
                    for name, values in cohorts.items()},
        "diagnostics": diagnostics(cohorts),
        "grid": {"policies": len(policy_grid()),
                 "selection": "positive mean on train AND validation; maximin of the two means",
                 "candidates": [{"policy": row["policy"],
                                 "maximin_mean_bps": row["maximin_mean_bps"],
                                 "train": row["scores"]["train"],
                                 "validation": row["scores"]["validation"]}
                                for row in ranked]},
        "holdout_protocol": "holdout simulated once, only for the single chosen policy",
        "promotion": "blocked; research study only, frozen forward protocol unchanged",
    }
    if chosen is None:
        report["chosen_policy"] = None
        report["conclusion"] = "no short-premium structure is positive on both in-sample cohorts; holdout untouched"
    else:
        policy = chosen["policy"]
        report["chosen_policy"] = {
            "policy": policy,
            "train": chosen["scores"]["train"],
            "validation": chosen["scores"]["validation"],
            "holdout": _stats([simulate(info, width_bps=policy["width_bps"],
                                        wing_bps=policy["wing_bps"],
                                        spread_pct=spread_pct)
                               for info in cohorts["holdout"]]),
            "holdout_sensitivity": {
                f"spread{pct:g}_iv{iv:g}": _stats(
                    [simulate(info, width_bps=policy["width_bps"],
                              wing_bps=policy["wing_bps"], spread_pct=pct,
                              iv_factor=iv)
                     for info in cohorts["holdout"]])
                for pct in SPREAD_SENSITIVITY for iv in IV_SENSITIVITY},
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/short_premium_study.json"))
    parser.add_argument("--spread-pct", type=float, default=0.01,
                        help="Spread cost as a fraction of traded premium")
    parser.add_argument("--mode", choices=("model", "comparison"), default="model")
    parser.add_argument("--options-db", type=Path, default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--option-feed", choices=("indicative", "opra"), default="indicative")
    args = parser.parse_args(argv)
    sessions = _read_sessions(args.csv)
    report = build_report(
        sessions, spread_pct=args.spread_pct,
        source_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest())
    if args.mode == "comparison":
        from execution_autopsy import read_events
        from straddle_replay import comparison

        events = read_events(args.options_db, ("option_universe", "straddle_quote")) if args.options_db.is_file() else []
        report["quote_comparison"] = comparison(events, breakout_events(sessions),
            args.option_feed, args.spread_pct, report["chosen_policy"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8",
                   newline="\n")
    tmp.replace(args.out)
    print(json.dumps({"diagnostics": report["diagnostics"]["validation"],
                      "candidates": report["grid"]["candidates"][:3],
                      "chosen_policy": report["chosen_policy"],
                      "conclusion": report.get("conclusion")}, indent=2))


if __name__ == "__main__":
    main()
