"""Offline cost checks for the frozen share and directional-return replays."""
import argparse
from bisect import bisect_right
from datetime import datetime
import json
from math import isfinite
from pathlib import Path
from statistics import mean

from execution_autopsy import parse_fills, read_events, structural_costs
import exit_vol_study as exits
from gap_study import _quantiles, split_cohorts
from nn_forecast import _read_sessions
import spy_orb

# Research sufficiency floor, fixed before scoring. Counts refer to distinct
# fills for each side, across multiple dates, in the instrument being replayed.
MIN_FILLS = 20
MIN_DAYS = 5


def summary(values):
    return {"n": len(values), "quartiles_bps": _quantiles(values) if values else None,
            "mean_bps": mean(values) if values else None}


def stock_observations(events, fills, feed):
    """Match each SPY paper fill only to a fresh quote already observable then."""
    quotes = []
    seen = set()
    for event in events:
        p = event["payload"]
        if event["kind"] != "spy_quote" or p.get("quality") != "fresh" or p.get("feed") != feed:
            continue
        q = p.get("quote") or {}
        try:
            bid, ask = float(q["bp"]), float(q["ap"])
            observed = datetime.fromisoformat(event["observed_at"])
            source = datetime.fromisoformat(q["t"])
        except (ValueError, KeyError, TypeError):
            continue
        identity = (source, bid, ask)
        if (identity in seen or not isfinite(ask) or not 0 < bid <= ask or
                not 0 <= (observed - source).total_seconds() <= 30):
            continue
        seen.add(identity)
        quotes.append((observed, source, (bid + ask) / 2, 20000 * (ask - bid) / (bid + ask)))
    quotes.sort()
    times = [q[0] for q in quotes]
    samples = []
    for fill in fills:
        if fill["symbol"] != "SPY" or fill["side"] not in ("buy", "sell"):
            continue
        when = fill["at"]
        i = bisect_right(times, when) - 1
        if i < 0 or (when - quotes[i][1]).total_seconds() > 30:
            continue
        price = fill["price"]
        if not isfinite(price) or price <= 0:
            continue
        side = fill["side"]
        cost = (price / quotes[i][2] - 1) * (1 if side == "buy" else -1) * 10000
        samples.append((when.astimezone(spy_orb.ET).date().isoformat(), side, cost))
    return quotes, samples


def historical_rates(samples, day):
    sides = {}
    for side in ("buy", "sell"):
        prior = [(d, cost) for d, s, cost in samples if d < day and s == side]
        if len(prior) < MIN_FILLS or len({d for d, _ in prior}) < MIN_DAYS:
            return None
        sides[side] = mean(cost for _, cost in prior)
    return sides


def empirical_column(values, required):
    return {"status": "estimated" if required and len(values) == required else "insufficient data",
            "eligible_trades": len(values), "required_trades": required,
            "expected_net_total": round(sum(values), 6) if required and len(values) == required else None,
            "expected_mean_per_trade": mean(values) if required and len(values) == required else None}


def report(csv_path, autopsy, options_db, forward_db, feed):
    evidence = read_events(options_db, ("option_chain_quote", "spy_quote")) if options_db.is_file() else []
    fills = parse_fills(read_events(forward_db, ("account_activity",))) if forward_db.is_file() else []
    stock_quotes, samples = stock_observations(evidence, fills, feed)
    raw_options = [e for e in evidence if e["kind"] == "option_chain_quote"]
    structural = structural_costs(raw_options) if raw_options else autopsy["structural"]
    trips = autopsy["fills"]["trips"]
    option_slip = {}
    for leg, sign in (("entry", 1), ("exit", -1)):
        values = [10000 * sign * (t[leg + "_price"] / t[leg + "_mid"] - 1)
                  for t in trips if t.get(leg + "_mid")]
        option_slip[leg] = summary(values)
    frozen = spy_orb.run(csv_path)
    sessions = _read_sessions(csv_path)
    events = split_cohorts(exits.breakout_events(sessions))
    vol = exits.build_report(sessions, source_sha256=frozen["input_sha256"])
    rates = {day: historical_rates(samples, day) for day in sessions}
    evidence_summary = {
        "options": {"spread_source": "capture ledger" if raw_options else "execution_autopsy.json",
                    "observations": structural["usable_quotes"], "days": structural.get("days", []),
                    "full_spread_fraction_of_option_mid_quartiles": structural.get("spread_pct_of_mid_quartiles"),
                    "paper_fill_vs_nearest_mid_bps": option_slip, "round_trips": len(trips),
                    "slippage_note": "Autopsy uses nearest quotes in either direction. Descriptive only."},
        "shares": {"feed": feed, "observed_full_spread": summary([q[3] for q in stock_quotes]),
                   "paper_fill_vs_prior_mid": {s: summary([v for _, side, v in samples if side == s])
                                               for s in ("buy", "sell")}},
        "calibration": f"Use only prior dates with >= {MIN_FILLS} matched share fills per side on >= {MIN_DAYS} dates per side. Signed fill-to-mid costs include spread. No option-premium bps applied to shares.",
        "method": "Expected cost uses the mean of each eligible side's empirical observations. Assumes execution on the historical simulated trades. Zero on no-trade sessions.",
    }
    out = {"evidence": evidence_summary, "source_sha256": frozen["input_sha256"],
           "spy_orb_usd": {}, "exit_vol_underlying_bps": {},
           "exit_vol_grid_at_assumed_10bps": {"policies": vol["grid"]["policies"],
                        "selected": vol["chosen_policy"], "conclusion": vol.get("conclusion")},
           "promotion": "historical research only"}
    groups = {"train": [d for d in sessions if d[:4] == "2024"],
              "validation": [d for d in sessions if d[:4] == "2025"],
              "holdout": [d for d in sessions if d >= "2026-01-01"]}
    for cohort, days in groups.items():
        dates = set(days)
        trades = [t for t in frozen["trades"] if t["date"] in dates]
        dollars = []
        for t in trades:
            r = rates[t["date"]]
            if r:
                dollars.append(t["pnl"]["0"] - t["shares"] * (
                    t["entry"] * r["buy"] + t["exit"] * r["sell"]) / 10000 - 2)
        out["spy_orb_usd"][cohort] = {
            "sessions": len(dates), "trades": len(trades),
            "assumed_net_total_by_bps_per_side": {
                str(b): round(sum(t["pnl"][str(b)] for t in trades), 2) for b in (0, 5, 10, 20)},
            "empirical_plus_assumed_1_usd_per_side": empirical_column(dollars, len(trades))}
        policies = {"baseline": vol["baseline_policy"]["policy"]}
        if vol["chosen_policy"]:
            policies["chosen"] = vol["chosen_policy"]["policy"]
        scores = {}
        for name, policy in policies.items():
            gross = [(e["day"], exits.simulate_exit(e, target_bps=policy["target_bps"],
                       stop_bps=policy["stop_bps"], horizon=policy["horizon"])) for e in events[cohort]]
            net = [g - sum(rates[d].values()) for d, g in gross if rates[d]]
            scores[name] = {"trades": len(gross), "sessions": len(days),
                "assumed_mean_per_trade_by_round_trip_bps": {
                    str(b): mean(g for _, g in gross) - b if gross else None for b in (0, 5, 10, 20, 50)},
                "empirical_round_trip": empirical_column(net, len(gross))}
        out["exit_vol_underlying_bps"][cohort] = scores
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--autopsy", type=Path, default=Path("results/research/execution_autopsy.json"))
    parser.add_argument("--options-db", type=Path, default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--forward-db", type=Path, default=Path("data/forward_evidence.sqlite"))
    parser.add_argument("--stock-feed", choices=("sip", "iex"), default="sip")
    parser.add_argument("--out", type=Path, default=Path("results/research/empirical_costs.json"))
    args = parser.parse_args()
    result = report(args.csv, json.loads(args.autopsy.read_text()), args.options_db,
                    args.forward_db, args.stock_feed)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
