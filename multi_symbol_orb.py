"""Historical ORB research with independent sleeves and date-clustered inference."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np

import spy_orb
from universe_data import DIRECTORY, PROTOCOL, build_manifest, daily_metrics, first_date, membership

REFERENCE = Path("data/spy_1min.csv")
GOLD = Path("results/spy_orb.json")
LEVELS = (0, 5, 10, 20)


def spy_gate():
    actual = spy_orb.run_symbols({"SPY": REFERENCE})["SPY"]
    serialized = json.dumps(actual, indent=2) + "\n"
    if serialized != GOLD.read_text(encoding="utf-8"):
        raise ValueError("SPY replay differs from the published JSON; universe scoring blocked")
    return {"passed": True, "report_sha256_lf": hashlib.sha256(serialized.encode()).hexdigest(),
            "sessions": actual["sessions_complete"], "holdout_trades": actual["summaries"]["holdout"]["trades"]}


def cohort(day, protocol):
    if day < protocol["train_start"]:
        return None
    if day < protocol["validation_start"]:
        return "train"
    if day < protocol["holdout_start"]:
        return "validation"
    return "holdout"


def split_scores(dates, trades):
    result = {"sessions": len(dates), "trades": len(trades), "assumed_costs": {}}
    for b in LEVELS:
        pnl = [t["pnl"][str(b)] for t in trades]
        result["assumed_costs"][str(b)] = {
            "net_usd": round(sum(pnl), 2),
            "mean_usd_per_trade": sum(pnl) / len(pnl) if pnl else None,
            "win_rate": sum(v > 0 for v in pnl) / len(pnl) if pnl else None}
    return result


def bootstrap_interval(totals, sizes, samples, seed):
    """Sample clusters with replacement, preserving the symbol-day denominator."""
    if not len(sizes):
        return None
    # Group identical (total P&L, exposure count) pairs for large universes.
    # A multinomial draw gives the same bootstrap law as sampling individual units.
    units, freq = np.unique(np.column_stack([totals, sizes]), axis=0, return_counts=True)
    rng = np.random.default_rng(seed)
    draws = []
    for start in range(0, samples, 50):
        counts = rng.multinomial(len(sizes), freq / len(sizes), size=min(50, samples - start))
        draws.extend((counts @ units[:, 0]) / (counts @ units[:, 1]))
    draws.sort()
    return [round(float(draws[int(q * samples)]), 3) for q in (.025, .975)]


def effective_trades(trades):
    """Ratio of iid to date-cluster sandwich variance on realized trade P&L."""
    n = len(trades)
    if n < 2:
        return None
    pnl = np.array([t["pnl"]["5"] for t in trades])
    residuals = pnl - pnl.mean()
    daily = defaultdict(float)
    for t, residual in zip(trades, residuals):
        daily[t["date"]] += residual
    g = len(daily)
    if g < 2:
        return None
    iid = (residuals @ residuals) * n / (n - 1)
    clustered = sum(x*x for x in daily.values()) * g / (g-1)
    if not iid:
        return None
    return round(min(n, n * iid / clustered), 2) if clustered else n


def pooled(dates_by_symbol, trades_by_symbol, protocol):
    by_date = defaultdict(list)
    traded = []
    breadth = []
    for symbol, dates in sorted(dates_by_symbol.items()):
        trades = trades_by_symbol[symbol]
        trade_map = {t["date"]: t for t in trades}
        traded.extend(trades)
        if dates:
            breadth.append(sum(t["pnl"]["5"] for t in trades))
        for day in sorted(dates):
            by_date[day].append(trade_map.get(day))
    days = sorted(by_date)
    counts = np.array([len(by_date[d]) for d in days])
    n = int(counts.sum())
    out = {"trades": len(traded), "effective_trades_5bps": effective_trades(traded),
           "distinct_trade_dates": len({t["date"] for t in traded}), "dates": len(days),
           "symbol_sessions": n, "symbols_represented": len(breadth),
           "net_positive_symbols_5bps": sum(x > 0 for x in breadth), "by_assumed_bps": {}}
    samples, seed = protocol["bootstrap_samples"], protocol["bootstrap_seed"]
    for level in LEVELS:
        totals, observations = [], []
        for day in days:
            values = [t["pnl"][str(level)] if t else 0.0 for t in by_date[day]]
            observations.extend(values)
            totals.append(sum(values))
        if len(days) == n:
            # Identical sampling units. Reuse the published RNG and percentile convention.
            ci = spy_orb.session_bootstrap_mean(days, traded, level, samples=samples)
            iid, clustered = ci, ci
        else:
            iid = bootstrap_interval(observations, np.ones(n, dtype=int), samples, seed)
            clustered = bootstrap_interval(totals, counts, samples, seed)
        out["by_assumed_bps"][str(level)] = {
            "net_usd": round(sum(totals), 2), "mean_usd_per_symbol_session": sum(totals)/n if n else None,
            "symbol_day_iid_95ci": iid, "date_clustered_95ci": clustered}
    out["headline_date_clustered_95ci_usd_5bps"] = out["by_assumed_bps"]["5"]["date_clustered_95ci"]
    return out


def requested_symbol_results(symbols, sleeves):
    """Report the named basket using the same eligible sessions and frozen sleeve results."""
    rows = {}
    for symbol in symbols:
        if symbol not in sleeves:
            rows[symbol] = {"status": "missing minute data", "holdout": None}
            continue
        holdout = sleeves[symbol]["chronological"]["holdout"]
        rows[symbol] = {
            "status": "evaluated" if holdout["sessions"] else "no eligible holdout sessions",
            "holdout": {"sessions": holdout["sessions"], "trades": holdout["trades"],
                        "net_usd_5bps": holdout["assumed_costs"]["5"]["net_usd"]
                        if holdout["sessions"] else None},
        }
    return rows


def run(directory=DIRECTORY):
    protocol = json.loads(PROTOCOL.read_text())
    gate = spy_gate()
    manifest = json.loads((directory / "manifest.json").read_text())
    if build_manifest(directory, manifest["symbols"]) != manifest:
        raise ValueError("manifest content or metadata mismatch")
    paths = {s: directory / f"{s}_1min.csv" for s in manifest["symbols"]}
    metrics = {s: daily_metrics(path) for s, path in paths.items()}
    # The SPY CSV under the manifest is the reference calendar of this dataset.
    calendar = sorted(metrics["SPY"])
    members, tradable = membership(calendar, metrics, {s: first_date(e) for s, e in
                                    manifest["symbols"].items()}, protocol)
    sleeves = spy_orb.run_symbols(paths, eligible_dates=tradable, initial_cash=protocol["sleeve_usd"],
        max_loss=protocol["max_planned_loss_usd"], bps_levels=protocol["cost_bps_per_side"],
        fee_per_side=protocol["assumed_fee_usd_per_side_at_nonzero_bps"], holdout=protocol["holdout_start"])
    pooled_scores = {}
    for phase in ("train", "validation", "holdout"):
        sub_dates = {s: {d for d in days if cohort(d, protocol) == phase} for s, days in tradable.items()}
        sub_trades = {s: [t for t in v["trades"] if t["date"] in sub_dates[s]] for s,v in sleeves.items()}
        for s, v in sleeves.items():
            v.setdefault("chronological", {})[phase] = split_scores(sub_dates[s], sub_trades[s])
        pooled_scores[phase] = pooled(sub_dates, sub_trades, protocol)
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    return {"protocol": protocol, "manifest_sha256_canonical_json": hashlib.sha256(canonical).hexdigest(),
            "input_manifest": manifest,
            "adjustment": manifest["adjustment"], "spy_regression_gate": gate, "per_symbol": sleeves,
            "membership": {d: {"count": len(s), "symbols": s} for d,s in members.items()},
            "pooled": pooled_scores,
            "requested_basket": requested_symbol_results(protocol["requested_symbols"], sleeves)}


def markdown(result):
    symbols = sorted(result["per_symbol"])
    coverage = f"{symbols[0]} only" if len(symbols) == 1 else f"{len(symbols)} symbols"
    lines = ["# Multi-symbol ORB replay", "",
             "The SPY parity gate matched the entire published JSON. The universe run applies seasoning and liquidity criteria before each session.",
             "", "| Cohort | Tradable symbol-days | Trades | Effective trades | Net USD at 5 bps | Date-clustered 95% CI, USD/symbol-day | Positive symbols |",
             "| --- | ---: | ---: | ---: | ---: | --- | ---: |"]
    for phase, r in result["pooled"].items():
        lines.append(f"| {phase} | {r['symbol_sessions']} | {r['trades']} | {r['effective_trades_5bps']} | "
                     f"{r['by_assumed_bps']['5']['net_usd']:.2f} | {r['headline_date_clustered_95ci_usd_5bps']} | "
                     f"{r['net_positive_symbols_5bps']}/{r['symbols_represented']} |")
    hold = result["pooled"]["holdout"]
    interval = hold["headline_date_clustered_95ci_usd_5bps"]
    if interval and interval[0] > 0:
        conclusion = "The retrospective after-cost clustered interval clears zero. Forward validation requires a separate, future protocol."
    else:
        conclusion = "The after-cost clustered lower bound does not clear zero. There is no demonstrated positive edge."
    lines += ["", conclusion, "",
              "| Holdout assumed bps per side | P&L, USD | Mean USD per tradable symbol-day | Date-clustered 95% CI |",
              "| ---: | ---: | ---: | --- |"]
    for b, row in hold["by_assumed_bps"].items():
        mean = row["mean_usd_per_symbol_session"]
        interval = row["date_clustered_95ci"]
        mean_text = f"{mean:.3f}" if mean is not None else "—"
        lines.append(f"| {b} | {row['net_usd']:.2f} | {mean_text} | {interval or '—'} |")
    lines += ["", "The zero-cost case has no fees. The 5, 10 and 20 bps cases each include an assumed $1 per side.",
              "",
              "No-trade symbol-days contribute zero. "
              "The effective trade count estimates the variance discount from same-date clustering at this cost. "
              + ("With one symbol, the two intervals coincide and cross-symbol breadth cannot be tested."
               if len(result["per_symbol"]) == 1 else
               "The positive-symbol count includes each symbol with tradable sessions in the cohort."),
              "", "## DATA_SOURCE", "",
              f"The selected source for full-market minute history is {result['protocol']['full_market_data_source']}. "
              f"The input manifest for this replay covers {coverage}. "
              f"Its recorded adjustment policy is {result['adjustment']}. "
              "A multi-name run requires a common documented adjustment policy and a manifest covering every input. "
              "The frozen universe has no top-100 cap, so every qualifying name enters the study.", "",
              "To reproduce the replay, pass the directory containing the archived manifest and CSVs to "
              "`python3 multi_symbol_orb.py --directory INPUT_DIRECTORY --out OUTPUT.json`. To inventory additional existing CSVs, run "
              "`python universe_data.py --provenance PATH` with symbol-keyed source and adjustment metadata."]
    if "requested_basket" in result:
        lines += ["", "## Requested basket", "",
                  "SPY is the benchmark. Each requested symbol uses the study’s point-in-time eligibility rules and assumed 5 bps plus $1 per side.",
                  "", "| Symbol | Coverage | Holdout sessions | Trades | Net USD |",
                  "| --- | --- | ---: | ---: | ---: |"]
        rows = requested_symbol_results(["SPY"], result["per_symbol"])
        rows.update(result["requested_basket"])
        for symbol, row in rows.items():
            holdout = row["holdout"]
            values = ["—", "—", "—"]
            if holdout is not None:
                net = holdout["net_usd_5bps"]
                values = [str(holdout["sessions"]), str(holdout["trades"]),
                          f"{net:.2f}" if net is not None else "—"]
            lines.append("| " + " | ".join([symbol, row["status"], *values]) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DIRECTORY)
    parser.add_argument("--out", type=Path, default=Path("results/research/multi_symbol_orb.json"))
    args = parser.parse_args()
    result = run(args.directory)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    args.out.with_suffix(".md").write_text(markdown(result), encoding="utf-8")
