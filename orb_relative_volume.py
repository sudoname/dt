"""Paired research-only comparison of the preregistered volume filter on frozen ORB trades."""
import argparse
from collections import Counter, defaultdict, deque
from itertools import accumulate
import json
from pathlib import Path
from statistics import mean, median

from multi_symbol_orb import LEVELS, bootstrap_interval, cohort, spy_gate
from orb_sip_quotes import BASELINE, PROTOCOL, fingerprints, projection
from spy_orb import read_days
from universe_data import build_manifest


def volume_ratio(today, history, minute, required):
    if len(history) < required:
        return None
    typical = median(prior[minute] for prior in history)
    return today[minute] / typical if typical > 0 else None


def score(dates, trades, bootstrap):
    """Both arms use the same date clusters and all baseline tradable symbol-days."""
    days = sorted(dates)
    totals = {arm: dict.fromkeys(days, 0.) for arm in ("baseline", "filtered")}
    unknown = Counter()
    for day, retained, value in trades:
        for arm in totals:
            if arm == "filtered" and not retained:
                continue
            if value is None:
                unknown[arm] += 1
            else:
                totals[arm][day] += value
    def summarize(values):
        n = sum(dates.values())
        seq = [values[d] for d in days]
        return {"net_usd": round(sum(seq), 2), "mean_usd_per_symbol_day": round(sum(seq)/n, 5) if n else None,
                "date_clustered_95ci": bootstrap_interval(seq, [dates[d] for d in days],
                                                          bootstrap["bootstrap_samples"], bootstrap["bootstrap_seed"])}
    arms = {arm: summarize(totals[arm]) if not unknown[arm] else None for arm in totals}
    diff = {day: totals["filtered"][day]-totals["baseline"][day] for day in days}
    arms["paired_filtered_minus_baseline"] = summarize(diff) if not unknown else None
    arms["unresolved_trades"] = {arm: unknown[arm] for arm in totals}
    return arms


def group_stats(rows):
    def avg(vals):
        return round(mean(vals), 4) if vals else None
    marked = [r for r in rows if r["quote_status"] == "quote_marked"]
    return {"trades": len(rows), "mean_gross_continuation_bps": avg([r["gross_bps"] for r in rows]),
            "entry_halfspread_observations": sum(r["entry_halfspread_bps"] is not None for r in rows),
            "mean_entry_halfspread_bps": avg([r["entry_halfspread_bps"] for r in rows if r["entry_halfspread_bps"] is not None]),
            "exit_halfspread_observations": sum(r["exit_halfspread_bps"] is not None for r in rows),
            "mean_exit_halfspread_bps": avg([r["exit_halfspread_bps"] for r in rows if r["exit_halfspread_bps"] is not None]),
            "marked_round_trips": len(marked),
            "mean_displayed_round_trip_spread_usd_vs_mid": avg([r["spread_usd"] for r in marked]),
            "mean_modeled_net_usd_per_marked_trip": avg([r["quote_net"] for r in marked])}


def halfspread(q):
    return (q["ap"]-q["bp"])/(q["ap"]+q["bp"])*10000 if q is not None else None


def run(directory, quote_file=None):
    protocol = json.loads(PROTOCOL.read_text())
    baseline = json.loads(BASELINE.read_text())
    parent = baseline["protocol"]
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest != baseline["input_manifest"] or build_manifest(directory, manifest["symbols"]) != manifest:
        raise ValueError("SIP bars differ from registered baseline")
    if spy_gate() != baseline["spy_regression_gate"]:
        raise ValueError("frozen SPY reproduction mismatch")
    identity = fingerprints()
    observations = {}
    if quote_file is not None:
        archive = json.loads(quote_file.read_text())
        if archive.get("feed") != "sip" or any(archive.get(k) != v for k,v in identity.items()):
            raise ValueError("quote archive belongs to another protocol, feed or baseline")
        observations = archive["quotes"]
    opportunities = defaultdict(Counter)
    records = []
    for symbol, sleeve in baseline["per_symbol"].items():
        bars, _ = read_days(directory / f"{symbol}_1min.csv", with_volume=True)
        history = deque(maxlen=protocol["history_sessions"])
        trades = {t["date"]: t for t in sleeve["trades"]}
        for day, minutes in bars.items():
            cum = list(accumulate(b[4] for b in minutes))
            phase = cohort(day, parent)
            if symbol in baseline["membership"].get(day, {}).get("symbols", []):
                opportunities[phase][day] += 1
                if day in trades:
                    t = trades[day]
                    hr, minute = map(int, t["entry_at_et"].split(":"))
                    idx = hr * 60 + minute - 570 - 1
                    ratio = volume_ratio(cum, history, idx, history.maxlen)
                    retained = ratio is not None and ratio > protocol["threshold_exclusive"]
                    trade_id = symbol + "_" + day
                    evidence = observations.get(trade_id)
                    status, net = projection(evidence, t, protocol["fee_per_side_usd_assumed"],
                                             protocol["max_quote_age_seconds"])
                    spread_usd = None
                    if status == "quote_marked":
                        spread_usd = t["shares"] * sum(q["ap"] - q["bp"] for q in
                                                     (evidence["entry"], evidence["exit"])) / 2
                    records.append({"id": trade_id, "date": day, "phase": phase, "rvol": ratio,
                                    "retained": retained, "pnl": t["pnl"],
                                    "gross_bps": 10000*t["pnl"]["0"]/(t["shares"]*t["entry"]),
                                    "quote_status": status, "quote_net": net, "spread_usd": spread_usd,
                                    "entry_halfspread_bps": halfspread(evidence["entry"]) if evidence else None,
                                    "exit_halfspread_bps": halfspread(evidence["exit"]) if evidence else None})
            history.append(cum)
    if set(observations) - {r["id"] for r in records}:
        raise ValueError("unknown quote archive trades")
    cohorts = {}
    for phase, ref in baseline["pooled"].items():
        rows = [r for r in records if r["phase"] == phase]
        dates = opportunities[phase]
        if (len(rows), sum(dates.values())) != (ref["trades"], ref["symbol_sessions"]):
            raise ValueError("paired opportunities disagree with baseline")
        scenarios = {}
        for b in LEVELS:
            key = str(b)
            scenarios[key] = score(dates, [(r["date"], r["retained"], r["pnl"][key]) for r in rows], parent)
            if scenarios[key]["baseline"]["net_usd"] != ref["by_assumed_bps"][key]["net_usd"]:
                raise ValueError("baseline P&L mismatch")
        cohorts[phase] = {"dates": len(dates), "symbol_days": sum(dates.values()), "trades": len(rows),
                          "retained": group_stats([r for r in rows if r["retained"]]),
                          "skipped": group_stats([r for r in rows if not r["retained"]]),
                          "quote_status": dict(Counter(r["quote_status"] for r in rows)),
                          "quotes": score(dates, [(r["date"], r["retained"], r["quote_net"]) for r in rows], parent),
                          "assumed_bps_per_side": scenarios}
    return {"protocol": protocol, **identity, "manifest_sha256": baseline["manifest_sha256_canonical_json"],
            "quote_records_supplied": len(observations), "cohorts": cohorts,
            "decisions": {r["id"]: {k:r[k] for k in ("rvol","retained","quote_status","quote_net")} for r in records}}


def markdown(report):
    def show(v):
        return "unavailable" if v is None else f"{v:,.2f}"
    lines = ["# Opening-range breakout with a relative-volume filter", "",
             "One registered rule keeps breakouts whose cumulative share volume exceeds the same-time median over the preceding 20 complete sessions. All P&L uses the shared set of tradable symbol-days, including zero for a skipped entry.", "",
             "| Period | Symbol-days | Trades kept / baseline | Baseline net | Filtered net | Difference per symbol-day (paired 95% CI) |",
             "| --- | ---: | ---: | ---: | ---: | --- |"]
    for phase, r in report["cohorts"].items():
        s = r["assumed_bps_per_side"]["5"]
        delta = s["paired_filtered_minus_baseline"]
        lines.append(f"| {phase} | {r['symbol_days']} | {r['retained']['trades']}/{r['trades']} | "
                     f"${s['baseline']['net_usd']:,.2f} | ${s['filtered']['net_usd']:,.2f} | "
                     f"${delta['mean_usd_per_symbol_day']:.2f} {delta['date_clustered_95ci']} |")
    lines += ["", "The table assumes 5 bps per side plus $1 per side. Intervals resample trading dates jointly. The JSON includes the 0, 10 and 20 bps scenarios and the filtered arm’s own interval.", "",
              "| Period | Mean gross return to frozen exit, kept / skipped (bps per trade) | Quote-marked trades / baseline | Quote-net baseline / filtered (USD) |",
              "| --- | ---: | ---: | --- |"]
    for phase,r in report["cohorts"].items():
        q = r["quotes"]
        arms = " / ".join(show(q[a]["net_usd"] if q[a] else None) for a in ("baseline","filtered"))
        lines.append(f"| {phase} | {show(r['retained']['mean_gross_continuation_bps'])} / "
                     f"{show(r['skipped']['mean_gross_continuation_bps'])} | "
                     f"{r['quote_status'].get('quote_marked',0)}/{r['trades']} | {arms} |")
    lines += ["", "| Period | Mean displayed round-trip spread cost vs midpoint, kept / skipped (USD) | Marked round trips, kept / skipped |",
              "| --- | ---: | ---: |"]
    for phase, r in report["cohorts"].items():
        groups = [r["retained"], r["skipped"]]
        costs = " / ".join(show(g["mean_displayed_round_trip_spread_usd_vs_mid"]) for g in groups)
        counts = " / ".join(str(g["marked_round_trips"]) for g in groups)
        lines.append(f"| {phase} | {costs} | {counts} |")
    lines += ["", "Quote marks use displayed ask and bid, frozen sizes and exit minutes, a bid-trigger proxy for intraminute exits, and an assumed $1 per side. An unknown entry or exit suppresses the affected arm’s net. Insufficient displayed ask size at entry scores zero. The per-trip spread figures cover only resolved quote marks. The JSON reports entry and exit half-spreads and coverage for each group.",
              "", "The 2026 baseline period had already been inspected. This retrospective comparison cannot promote a strategy."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--directory", type=Path, default=Path("archives/sip_basket"))
    ap.add_argument("--quotes", type=Path)
    ap.add_argument("--out", type=Path, default=Path("results/research/orb_relative_volume.json"))
    args = ap.parse_args()
    report = run(args.directory, args.quotes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    args.out.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
