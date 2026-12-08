"""Publish a deliberately limited aggregate for the public static dashboard.

Only read private forward reports locally. Never copy raw sessions, order IDs,
contract symbols, quotes, account fields, or monetary paper outcomes to web.
"""
from __future__ import annotations

import argparse
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else None


def _phase(phase):
    return {"sessions": int(phase["sessions"]), "selected": int(phase["selected"]),
            "correct": int(phase["neural_correct_selected"]),
            "orb_correct_same_selected": int(phase["orb_correct_same_selected"]),
            "targets_touched_by_ohlc": int(phase["targets_touched_by_ohlc"]),
            "return_mae_bps": round(float(phase["return_mae_bps"]), 2),
            "zero_return_mae_bps": round(float(phase["zero_return_mae_bps"]), 2)}


def _rounded(value, digits=2):
    return None if value is None else round(float(value), digits)


def _profit_phase(name, phase, model_sha256=None):
    return {
        "name": name,
        "model_sha256_prefix": model_sha256[:12] if model_sha256 else None,
        "sessions": int(phase["sessions"]),
        "selected": int(phase["selected"]),
        "abstained": int(phase["abstained"]),
        "coverage": _rounded(phase["coverage"], 4),
        "direction_accuracy_selected": _rounded(
            phase["direction_accuracy_selected"], 4),
        "underlying_net_proxy_total_bps": _rounded(
            phase["underlying_net_proxy_total_bps"]),
        "underlying_net_proxy_mean_per_session_bps": _rounded(
            phase["underlying_net_proxy_mean_per_session_bps"]),
        "underlying_net_proxy_win_rate_selected": _rounded(
            phase["underlying_net_proxy_win_rate_selected"], 4),
        "underlying_net_proxy_max_drawdown_bps": _rounded(
            phase["underlying_net_proxy_max_drawdown_bps"]),
        "underlying_net_proxy_mean_95pct_lower_bps": _rounded(
            phase["underlying_net_proxy_mean_95pct_lower_bps"]),
    }


def _profitability_tournament(report):
    if not report or report.get("schema") != "dt-profitability-tournament-v1":
        return None
    source_models = report.get("models") or {}
    if not source_models:
        return None
    first = next(iter(source_models.values()))
    rows = [_profit_phase("ORB reference",
                          first["holdout"]["orb_same_sessions"])]
    titles = {
        "logistic_ridge": "Logistic + Ridge",
        "lightgbm": "LightGBM",
        "breakout_mlp": "Breakout MLP",
    }
    for key in ("logistic_ridge", "lightgbm", "breakout_mlp"):
        model = source_models.get(key)
        if model:
            rows.append(_profit_phase(titles[key], model["holdout"],
                                      model.get("model_sha256")))
    return {
        "evidence": "SPY directional proxy after assumed costs; not option P&L",
        "round_trip_cost_bps": _rounded(
            (report.get("config") or {}).get("underlying_round_trip_cost_bps")),
        "promotion": "blocked",
        "models": rows,
    }


def _options_tournament(tournament, validation):
    """Aggregate-only view of the simulated options tournament + validation.

    Dollars here are simulator outcomes on historical data (measured-spread
    friction model), never paper broker P&L. Per-day selections, contract
    symbols and file paths stay private.
    """
    if (not tournament or tournament.get("schema") != "dt-options-tournament-v1" or
            not validation or validation.get("schema") != "dt-options-validation-v1"):
        return None
    t_sha = (tournament.get("dataset") or {}).get("sha256")
    # A validation run against a different dataset must not appear paired.
    if not t_sha or t_sha != (validation.get("dataset") or {}).get("sha256"):
        return None
    boot = validation.get("bootstrap_holdout") or {}
    arms = tournament.get("arms") or {}
    rows = []
    for entry in tournament.get("leaderboard_holdout") or []:
        name = str(entry.get("arm"))[:64]
        cohorts = (arms.get(name) or {}).get("cohorts") or {}
        holdout = cohorts.get("holdout") or {}
        stats = boot.get(name) or {}
        rows.append({
            "arm": name,
            "holdout_selected": int(entry.get("holdout_n_selected", 0)),
            "holdout_filled": int(holdout.get("n_filled", 0)),
            "holdout_unresolved_selected": int(
                entry.get("holdout_unresolved_selected", 0)),
            "holdout_win_rate": _rounded(holdout.get("win_rate"), 4),
            "validation_net_usd": _rounded(
                (cohorts.get("validation") or {}).get("net_usd")),
            "holdout_net_usd": _rounded(entry.get("holdout_net_usd")),
            "holdout_net_usd_2x_friction": _rounded(
                ((holdout.get("net_usd_by_friction") or {}).get("2.0") or {})
                .get("net_usd")),
            "p_bonferroni": _rounded(stats.get("p_bonferroni"), 4),
            "significant_bonferroni": (bool(stats["significant_bonferroni"])
                                       if "significant_bonferroni" in stats else None),
            "ci95_usd": ([_rounded(x) for x in stats["ci95_usd"]]
                         if stats.get("ci95_usd") else None),
        })
    verdict = validation.get("verdict") or {}
    return {
        "evidence": "simulated option fills under a measured-spread friction model; "
                    "not paper broker P&L",
        "dataset_rows": int((tournament.get("dataset") or {}).get("rows", 0)),
        "dataset_sha256_prefix": t_sha[:12],
        "holdout_days": int(validation.get("holdout_days", 0)),
        "n_tested_arms": int(validation.get("n_tested_arms", 0)),
        "n_boot": int(validation.get("n_boot", 0)),
        "alpha": _rounded(validation.get("alpha"), 4),
        "any_tested_arm_significant_bonferroni": bool(
            verdict.get("any_tested_arm_significant_bonferroni")),
        "significant_arms": [str(a)[:64] for a in
                             (verdict.get("significant_arms") or [])],
        "promotion": "blocked",
        "arms": rows,
    }


def _strategy_comparison(report):
    if not report or report.get("schema") != "dt-paper-strategy-report-v1":
        return []
    rows = []
    for name, values in sorted((report.get("strategies") or {}).items()):
        unresolved = int(values.get("unresolved", 0))
        rows.append({
            "name": str(name)[:64],
            "decisions": int(values.get("decisions", 0)),
            "trades": int(values.get("trades", 0)),
            "abstentions": int(values.get("abstentions", 0)),
            "missed_fills": int(values.get("missed_fills", 0)),
            "exact_after_fee_outcomes": int(
                values.get("exact_after_fee_outcomes", 0)),
            "unresolved": unresolved,
            "pnl_state": "complete" if (
                values.get("complete_after_fee_pnl") is not None and
                unresolved == 0) else "blocked",
        })
    return rows


def _daily_section(latest, index):
    if not latest or latest.get("schema") != "dt-daily-public-v1":
        return None
    gate = latest.get("gate") or {}
    health = latest.get("health") or {}
    return {
        "latest": {
            "date": str(latest.get("date"))[:10],
            "generated_at_utc": latest.get("generated_at_utc"),
            "had_signal": bool((latest.get("today") or {}).get("had_signal")),
            "decisions": [{"strategy": str(row.get("strategy"))[:64],
                           "action": row.get("action"),
                           "direction": row.get("direction"),
                           "state": row.get("state")}
                          for row in (latest.get("today") or {}).get("decisions", [])],
            "gate": {key: gate.get(key) for key in (
                "paired_complete_sessions", "required_sessions", "entry_fills",
                "required_entry_fills", "review_date", "days_until_review",
                "promotion")},
            "health": {"paper_ok": bool(health.get("paper_ok")),
                       "capture_ok": bool(health.get("capture_ok"))},
            "recommendations": [
                {"severity": rec.get("severity"), "text": str(rec.get("text"))[:300]}
                for rec in (latest.get("recommendations") or [])
                if "$" not in str(rec.get("text"))][:6],
        },
        "archive_dates": [str(d)[:10] for d in ((index or {}).get("dates") or [])][:90],
    }


def _basket_holdout(report):
    if report is None:
        return None
    holdout = report["pooled"]["holdout"]
    scenario = holdout["by_assumed_bps"]["5"]
    return {"basket_symbols": len(report["input_manifest"]["symbols"]),
            "eligible_symbols": holdout["symbols_represented"],
            "trades": holdout["trades"], "symbol_days": holdout["symbol_sessions"],
            "net_usd_5bps": scenario["net_usd"],
            "date_clustered_95ci_usd_per_symbol_day": scenario["date_clustered_95ci"],
            "assumed_fee_per_side_usd": report["protocol"]["assumed_fee_usd_per_side_at_nonzero_bps"]}


def build(benchmark, validation, protocol, *, paired=None, shadow=None,
          execution=None, readiness=None, tournament=None, strategies=None,
          daily=None, daily_index=None, generated_at=None, basket=None, registry=None,
          options_tournament=None, options_validation=None):
    protocol_sha = hashlib.sha256(json.dumps(protocol, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    # A stale or differently frozen private report must not appear current.
    if paired and (paired.get("protocol") or {}).get("sha256") != protocol_sha:
        paired = None
    if readiness and readiness.get("protocol_start_date") != protocol["start_date"]:
        readiness = None
    if shadow:
        recent = [s for s in shadow.get("sessions", []) if
                  s.get("candidate_id", "").split(":")[1:2] and
                  s["candidate_id"].split(":")[1] >= protocol["start_date"]]
        shadow = {"sessions": recent, "capture_sessions": len(recent),
                  "counts": {state: sum(1 for s in recent for c in s.get("contract_coverage", [])
                    if c.get("state") == state) for state in ("mark_derived_fee_unknown", "unresolved")}}
    if execution:
        orders = [o for o in execution.get("orders", []) if
                  o.get("candidate_id", "").split(":")[1:2] and
                  o["candidate_id"].split(":")[1] >= protocol["start_date"]]
        execution = {"orders": orders,
                     "states": {state: sum(o.get("state") == state for o in orders)
                                for state in ("paper_fill_quote_comparable", "fill_quote_unresolved")},
                     "by_feed": {str(o["quote_feed"]): True for o in orders if o.get("quote_feed")}}
    models = []
    for key, title in (("logistic_ridge", "Logistic + Ridge"),
                       ("breakout_mlp", "Breakout MLP")):
        model = benchmark["models"][key]
        models.append({"name": title, "validation": _phase(model["validation"]),
                       "holdout": _phase(model["holdout"])})
    c = benchmark["cohorts"]
    report = {"schema": "dt11-public-dashboard-v1",
              "generated_at_utc": (generated_at or datetime.now(timezone.utc)).isoformat(),
              "historical": {"source_end": c["holdout"]["last"],
                 "multi_symbol_orb": _basket_holdout(basket),
                 "study_registry": {"count": len(registry["studies"])} if registry is not None else None,
                 "first_breakout_train_sessions": int(c["train"]["sessions"]),
                 "first_breakout_validation_sessions": int(c["validation"]["sessions"]),
                 "first_breakout_holdout_sessions": int(c["holdout"]["sessions"]),
                 "models": models,
                 "share_holdout_5bps_pnl_dollars": float(
                     validation["spy_summaries"]["holdout"]["by_cost_bps_per_side"]["5"]["net_pnl"]),
                 "note": "Historical SPY price-only direction/target diagnostics; the share "
                         "replay is a separate strategy. No option profit is inferred.",
                 "profitability_tournament": _profitability_tournament(tournament),
                 "options_tournament": _options_tournament(options_tournament,
                                                           options_validation)},
              "forward": {"protocol_start_date": protocol["start_date"],
                 "review_date": protocol["review_date"],
                 "minimum_complete_sessions": int(protocol["minimum_complete_sessions"]),
                 "minimum_exact_entry_fills": int(protocol["minimum_exact_entry_fills"]),
                 "capture_max_gap_seconds": int(protocol["capture_max_gap_seconds"]),
                 "frozen_model_sha256_prefix": protocol["model_sha256"][:12],
                 "candidate_sessions": int(paired["candidate_sessions"]) if paired else None,
                 "paired_complete_sessions": int(paired["paired_complete_sessions"]) if paired else None,
                 "exact_entry_fills": int(paired["entry_fills"]) if paired else None,
                 "promotion": "blocked" if not paired or paired["promotion"] != "eligible" else "eligible_on_paper",
                 "capture_plans": int(shadow["capture_sessions"]) if shadow else None,
                 "horizon_marked_contracts": int(shadow.get("counts", {}).get(
                     "mark_derived_fee_unknown", 0)) if shadow else None,
                 "unresolved_contracts": int(shadow.get("counts", {}).get(
                     "unresolved", 0)) if shadow else None,
                 "quote_path_states": ({k: sum(1 for s in shadow.get("sessions", [])
                     for r in s.get("quote_path_replay", {}).values() if r.get("state") == k)
                     for k in ("missed_limit", "mark_derived_assumed_cost", "unresolved", "abstain")}
                     if shadow else None),
                 "paper_fill_quote_comparable_orders": int(execution.get("states", {}).get(
                     "paper_fill_quote_comparable", 0)) if execution else None,
                 "paper_fill_quote_unresolved_orders": int(execution.get("states", {}).get(
                     "fill_quote_unresolved", 0)) if execution else None,
                 "collector_ready_at_export": bool(readiness["ready"]) if readiness else None,
                 "feed_labels": sorted(str(k) for k in execution.get("by_feed", {})) if execution else [],
                 "strategy_comparison": _strategy_comparison(strategies),
                 "strategy_decisions": sum(row["decisions"] for row in
                                           _strategy_comparison(strategies)),
                 "strategy_unresolved": sum(row["unresolved"] for row in
                                            _strategy_comparison(strategies)),
                 "decision_tracking": "separate strategy, candidate, model, order, fee and outcome ledgers",
                 "evidence": "aggregate counts only; private broker P&L and quote paths are not published",
                 "note": "No live refresh. Missing values mean no verified public export. Paper fills "
                         "and indicative quote marks do not establish live profitability."}}
    report["daily"] = _daily_section(daily, daily_index)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--benchmark", type=Path, default=ROOT / "results/breakout_benchmark.json")
    ap.add_argument("--validation", type=Path, default=ROOT / "results/validation.json")
    ap.add_argument("--protocol", type=Path, default=ROOT / "forward_protocol.json")
    ap.add_argument("--paired", type=Path, default=ROOT / "results/paired_paper_report.json")
    ap.add_argument("--shadow", type=Path, default=ROOT / "results/option_shadow_report.json")
    ap.add_argument("--execution", type=Path, default=ROOT / "results/execution_quality.json")
    ap.add_argument("--readiness", type=Path, default=ROOT / "results/capture_readiness.json")
    ap.add_argument("--tournament", type=Path,
                    default=ROOT / "results/profitability_tournament.json")
    ap.add_argument("--strategies", type=Path,
                    default=ROOT / "results/strategy_paper_report.json")
    ap.add_argument("--options-tournament", type=Path,
                    default=ROOT / "results/private/tournament.json")
    ap.add_argument("--options-validation", type=Path,
                    default=ROOT / "results/private/validation.json")
    ap.add_argument("--daily-dir", type=Path, default=ROOT / "results/daily")
    ap.add_argument("--out", type=Path, default=ROOT / "results/dashboard_data.json")
    args = ap.parse_args(argv)
    daily_index = _read(args.daily_dir / "index.json")
    daily = (_read(args.daily_dir / (daily_index["latest"] + ".json"))
             if daily_index and daily_index.get("latest") else None)
    result = build(_read(args.benchmark), _read(args.validation), _read(args.protocol),
                   paired=_read(args.paired), shadow=_read(args.shadow),
                   execution=_read(args.execution), readiness=_read(args.readiness),
                   tournament=_read(args.tournament), strategies=_read(args.strategies),
                   daily=daily, daily_index=daily_index,
                   basket=_read(ROOT / "results/research/multi_symbol_orb.json"),
                   registry=_read(ROOT / "studies/index.json"),
                   options_tournament=_read(args.options_tournament),
                   options_validation=_read(args.options_validation))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"public_snapshot": str(args.out), "promotion": result["forward"]["promotion"]}))


if __name__ == "__main__":
    main()
