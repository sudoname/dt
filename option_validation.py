"""Statistical validation of the profitability tournament (Phase 5).

Recomputes every tournament arm's selections through the shared
option_tournament.tournament_selections pipeline (seed 7, deterministic),
cross-checks the recomputed validation/holdout nets against the published
results/private/tournament.json (any mismatch raises), then:

- session-level circular block bootstrap (block=5 trading days) of each
  tested arm's holdout daily net series over the FULL holdout day universe
  (days with no selection contribute exactly $0, so abstention is priced
  in, never dropped). p_one_sided is the fraction of bootstrap resample
  totals <= 0 -- a percentile-bootstrap tail probability that the arm's
  holdout net is not positive, not a classical null-hypothesis p-value.
  Unresolved selections carry $0 here and are reported; per the protocol
  any unresolved_selected > 0 still blocks promotion.
- Bonferroni correction across the eight tested arms (m=8, alpha=0.05):
  an arm is significant only if p_one_sided * 8 < 0.05.
- reliability/Brier calibration of the logistic arm's P(value>0) on
  resolved holdout reference contracts.
- expanding-window walk-forward refit of the five per-contract value
  models at quarterly fold boundaries. This is a post-hoc robustness
  check ONLY: it refits on validation + earlier-holdout data after the
  single preregistered holdout pass, and each fold's threshold window
  (reference days after the protocol train_end, before the fold) overlaps
  the expanding fit window. Trades are strictly intraday, so day-disjoint
  folds are purged by construction and no embargo beyond the day boundary
  is required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from pathlib import Path

from nn_forecast import DEFAULT_MODEL
from option_tournament import (MODEL_ARMS, evaluate, load_rows, model_scores,
                               pick_threshold, reference_rows, select,
                               tournament_selections, train_models)

SEED = 7
ALPHA = 0.05
N_BOOT = 10000
BLOCK = 5
TRAIN_END = "2024-12-31"
TESTED_ARMS = ("logistic", "ridge", "lightgbm", "mlp", "rf", "ensemble",
               "cost_adjusted_selection", "frozen_nn_gate")
FOLD_STARTS = ("2025-07-01", "2025-10-01", "2026-01-01", "2026-04-01",
               "2026-07-01", "2026-10-01")


def daily_net(selected, days):
    """Per-day net over the full day universe; $0 where nothing resolved."""
    by_day = {}
    for row in selected:
        value = row["targets"]["decision_value_usd"] or 0.0
        by_day[row["day"]] = by_day.get(row["day"], 0.0) + value
    return [by_day.get(day, 0.0) for day in days]


def block_bootstrap(series, *, n_boot=N_BOOT, block=BLOCK, seed=SEED):
    """Circular block bootstrap of the series total."""
    n = len(series)
    observed = round(sum(series), 2)
    if n == 0:
        return {"observed_net_usd": 0.0, "n_days": 0,
                "ci95_usd": [0.0, 0.0], "p_one_sided": 1.0}
    rng = random.Random(seed)
    totals = []
    for _ in range(n_boot):
        total, count = 0.0, 0
        while count < n:
            start = rng.randrange(n)
            for j in range(min(block, n - count)):
                total += series[(start + j) % n]
            count += min(block, n - count)
        totals.append(total)
    totals.sort()
    lo = totals[int(0.025 * n_boot)]
    hi = totals[min(n_boot - 1, int(0.975 * n_boot))]
    return {"observed_net_usd": observed, "n_days": n,
            "ci95_usd": [round(lo, 2), round(hi, 2)],
            "p_one_sided": round(sum(t <= 0 for t in totals) / n_boot, 6)}


def calibration(probs, outcomes, *, bins=10):
    """Reliability table + Brier score for predicted probabilities."""
    n = len(probs)
    table = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        pair = [(p, o) for p, o in zip(probs, outcomes)
                if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if pair:
            table.append({
                "bin": f"[{lo:.1f},{hi:.1f})", "n": len(pair),
                "mean_predicted": round(sum(p for p, _ in pair)
                                        / len(pair), 4),
                "observed_rate": round(sum(o for _, o in pair)
                                       / len(pair), 4)})
    brier = (round(sum((p - o) ** 2 for p, o in zip(probs, outcomes)) / n, 6)
             if n else None)
    return {"n": n, "brier": brier, "bins": table}


def walk_forward(rows, *, fold_starts=FOLD_STARTS, quick=False):
    """Expanding-window refit of the five value models (robustness only)."""
    refs = reference_rows(rows)
    bounds = list(fold_starts) + ["9999-12-31"]
    totals = {name: {"n_selected": 0, "unresolved_selected": 0,
                     "net_usd": 0.0} for name in MODEL_ARMS}
    folds = []
    for start, end in zip(bounds, bounds[1:]):
        fold_refs = [r for r in refs if start <= r["day"] < end]
        fit = [r for r in rows if r["day"] < start
               and r["targets"]["decision_value_usd"] is not None]
        if not fold_refs or not fit:
            continue
        thr_refs = [r for r in refs if TRAIN_END < r["day"] < start]
        models = train_models(fit, quick=quick)
        thr_scores = model_scores(models, thr_refs)
        fold_scores = model_scores(models, fold_refs)
        fold_out = {"fold_start": start,
                    "fold_end": None if end == "9999-12-31" else end,
                    "n_fit_rows": len(fit),
                    "n_threshold_refs": len(thr_refs),
                    "n_fold_refs": len(fold_refs), "arms": {}}
        for name in MODEL_ARMS:
            threshold, _ = pick_threshold(thr_scores[name], thr_refs)
            out = evaluate(select(fold_scores[name], fold_refs, threshold))
            fold_out["arms"][name] = {
                "threshold": None if threshold == math.inf else threshold,
                "n_selected": out["n_selected"],
                "unresolved_selected": out["unresolved_selected"],
                "net_usd": out["net_usd"]}
            totals[name]["n_selected"] += out["n_selected"]
            totals[name]["unresolved_selected"] += out["unresolved_selected"]
            totals[name]["net_usd"] = round(
                totals[name]["net_usd"] + out["net_usd"], 2)
        folds.append(fold_out)
    return {"fold_starts": list(fold_starts), "folds": folds,
            "totals": totals,
            "note": "Post-hoc robustness check only: refits on data after "
                    "the single preregistered holdout pass; each fold's "
                    "threshold window overlaps the expanding fit window. "
                    "Trades are intraday, so day-disjoint folds are purged "
                    "by construction."}


def cross_check(selections, tournament):
    """Recomputed nets must match the published tournament exactly."""
    checked, max_diff = 0, 0.0
    for name, per_cohort in selections.items():
        for cohort_name, sel in per_cohort.items():
            got = evaluate(sel)["net_usd"]
            pub = tournament["arms"][name]["cohorts"][cohort_name]["net_usd"]
            diff = abs(got - pub)
            if diff > 0.01:
                raise ValueError(
                    f"cross-check failed for {name}/{cohort_name}: "
                    f"recomputed {got} != published {pub}")
            checked += 1
            max_diff = max(max_diff, diff)
    return {"cells_checked": checked, "max_abs_diff_usd": round(max_diff, 6),
            "ok": True}


def run(dataset_path, tournament_path, out_path, *,
        model_path=DEFAULT_MODEL, n_boot=N_BOOT, quick=False, log=print):
    dataset_path = Path(dataset_path)
    rows = load_rows(dataset_path)
    nn = json.loads(Path(model_path).read_text(encoding="utf-8"))
    tournament = json.loads(Path(tournament_path).read_text(encoding="utf-8"))
    bundle = tournament_selections(rows, nn, quick=quick)
    check = cross_check(bundle["selections"], tournament)
    holdout_days = sorted({r["day"] for r in bundle["cohorts"]["holdout"]})
    bootstrap = {}
    for name in TESTED_ARMS:
        sel = bundle["selections"][name].get("holdout", [])
        boot = block_bootstrap(daily_net(sel, holdout_days), n_boot=n_boot)
        out = evaluate(sel)
        p_adj = min(1.0, boot["p_one_sided"] * len(TESTED_ARMS))
        bootstrap[name] = {
            **boot, "n_selected": out["n_selected"],
            "unresolved_selected": out["unresolved_selected"],
            "p_bonferroni": round(p_adj, 6),
            "significant_bonferroni": p_adj < ALPHA}
    resolved = [r for r in bundle["ref_cohorts"]["holdout"]
                if r["targets"]["decision_value_usd"] is not None]
    probs = (model_scores({"logistic": bundle["models"]["logistic"]},
                          resolved)["logistic"] if resolved else [])
    outcomes = [int(r["targets"]["decision_value_usd"] > 0)
                for r in resolved]
    significant = sorted(name for name, b in bootstrap.items()
                         if b["significant_bonferroni"])
    result = {
        "schema": "dt-options-validation-v1", "seed": SEED, "quick": quick,
        "alpha": ALPHA, "n_tested_arms": len(TESTED_ARMS),
        "n_boot": n_boot, "block_days": BLOCK,
        "dataset": {"path": str(dataset_path),
                    "sha256": hashlib.sha256(
                        dataset_path.read_bytes()).hexdigest(),
                    "rows": len(rows)},
        "tournament_cross_check": check,
        "holdout_days": len(holdout_days),
        "bootstrap_holdout": bootstrap,
        "calibration_logistic_holdout": calibration(probs, outcomes),
        "walk_forward": walk_forward(rows, quick=quick),
        "verdict": {
            "any_tested_arm_significant_bonferroni": bool(significant),
            "significant_arms": significant,
            "note": "Significance here is necessary, never sufficient: "
                    "promotion additionally requires the preregistered "
                    "profitability_protocol.json gates (>=100 exact entry "
                    "fills, unresolved_selected == 0, and mark-derived "
                    "results can never promote)."}}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(out_path)
    log(json.dumps({"cross_check": check, "holdout_days": len(holdout_days),
                    "bootstrap_holdout": {
                        name: {k: b[k] for k in
                               ("observed_net_usd", "ci95_usd",
                                "p_one_sided", "p_bonferroni",
                                "significant_bonferroni")}
                        for name, b in bootstrap.items()},
                    "verdict": result["verdict"],
                    "out": str(out_path)}, indent=2))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path,
                        default=Path("results/private/ml_dataset.jsonl"))
    parser.add_argument("--tournament", type=Path,
                        default=Path("results/private/tournament.json"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/private/validation.json"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--n-boot", type=int, default=N_BOOT)
    parser.add_argument("--quick", action="store_true",
                        help="small models (tests only)")
    args = parser.parse_args(argv)
    run(args.dataset, args.tournament, args.out, model_path=args.model,
        n_boot=args.n_boot, quick=args.quick)


if __name__ == "__main__":
    main()
