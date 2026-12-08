"""Profitability tournament over the point-in-time ML dataset.

Runs the preregistered research arms (profitability_protocol.json) plus the
honest baselines against results/private/ml_dataset.jsonl. Protocol split:
models fit on the train cohort only, selection thresholds are frozen on the
validation cohort, and the holdout cohort is evaluated exactly once with
those frozen choices. The no-trade arm ($0) is a first-class competitor --
an arm is only interesting if it beats doing nothing, never merely another
losing arm.

Accounting is complete: every selected row is counted; rows the simulator
could not resolve (unresolved / no_evidence) carry no value but are reported
as unresolved_selected, which blocks promotion per the protocol. Missed
fills and screened entries count as exactly $0. Per-friction nets
(1x/1.25x/1.5x/2x of the measured spread) report cost robustness.

Arms:
- no_trade, trade_all_contracts, trade_all_reference (ORB plan direction);
- frozen_nn_gate: the frozen SPY MLP direction (margin 0.10) must agree with
  the plan direction; only days after the artifact's train_end are scored;
- logistic, ridge, lightgbm, mlp, rf: per-contract models of
  decision_value_usd (logistic: P(value>0)) scored on the day's reference
  contract; ensemble averages their z-scored outputs;
- cost_adjusted_selection: the LightGBM value model picks the best of the
  day's planned contracts, trading only above the frozen threshold.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from nn_forecast import DEFAULT_MODEL, _network, _softmax, neural_direction
from nn_forecast import FEATURES as NN_FEATURES
from option_ml_dataset import FEATURE_NAMES, parse_occ

SEED = 7
COHORTS = ("train", "validation", "holdout")
FRICTION_KEYS = ("1.0", "1.25", "1.5", "2.0")
MODEL_ARMS = ("logistic", "ridge", "lightgbm", "mlp", "rf")
ARM_KINDS = {
    "no_trade": "baseline",
    "trade_all_contracts": "baseline",
    "trade_all_reference": "baseline (ORB plan direction)",
    "frozen_nn_gate": "frozen SPY MLP direction agrees with plan direction",
    "cost_adjusted_selection":
        "LightGBM argmax over the day's planned contracts",
    **{name: "per-contract value model scored on reference contract"
       for name in MODEL_ARMS + ("ensemble",)}}

_I_DTE = FEATURE_NAMES.index("days_to_expiry")
_I_DIST = FEATURE_NAMES.index("abs_strike_distance_bps")


def load_rows(path):
    with Path(path).open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def reference_rows(rows):
    """One contract per day: direction-matched right, nearest strike/expiry."""
    best = {}
    for row in rows:
        _expiry, right, _strike = parse_occ(row["symbol"])
        if right != ("C" if row["direction"] == "call" else "P"):
            continue
        key = (row["features"][_I_DTE], row["features"][_I_DIST],
               row["symbol"])
        day = row["day"]
        if day not in best or key < best[day][0]:
            best[day] = (key, row)
    return [best[day][1] for day in sorted(best)]


def evaluate(rows):
    """Complete accounting for a selection of dataset rows."""
    resolved = [r for r in rows
                if r["targets"]["decision_value_usd"] is not None]
    values = [r["targets"]["decision_value_usd"] for r in resolved]
    by_friction = {}
    for key in FRICTION_KEYS:
        vals = [r["decision_value_usd_by_friction"][key] for r in rows
                if r["decision_value_usd_by_friction"][key] is not None]
        by_friction[key] = {"n": len(vals), "net_usd": round(sum(vals), 2)}
    n = len(resolved)
    return {"n_selected": len(rows), "n_resolved": n,
            "unresolved_selected": len(rows) - n,
            "n_filled": sum(r["targets"]["filled"] == 1 for r in resolved),
            "net_usd": round(sum(values), 2),
            "mean_usd": round(sum(values) / n, 4) if n else 0.0,
            "win_rate": round(sum(v > 0 for v in values) / n, 4) if n else 0.0,
            "net_usd_by_friction": by_friction}


def nn_direction(model, spy_features, margin=0.10):
    """Frozen-artifact direction from the dataset's 10 SPY features."""
    z = [(v - m) / s for v, m, s in zip(spy_features, model["mean"],
                                        model["scale"])]
    logits = _network(z, model["classifier"])
    p = _softmax([v / model["temperature"] for v in logits])
    return neural_direction({"p_down": p[0], "p_neutral": p[1],
                             "p_up": p[2]}, margin)


def train_models(rows, *, seed=SEED, quick=False):
    """Fit the five protocol model arms on resolved train-cohort rows."""
    import lightgbm  # noqa: F401  must load before sklearn on Windows
    import numpy as np
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    X = np.asarray([r["features"] for r in rows], dtype=float)
    y = np.asarray([r["targets"]["decision_value_usd"] for r in rows],
                   dtype=float)
    trees = 20 if quick else 300
    models = {
        "logistic": make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=2000, random_state=seed)),
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
        "lightgbm": lightgbm.LGBMRegressor(
            n_estimators=trees, learning_rate=0.05, num_leaves=15,
            min_child_samples=5 if quick else 20, random_state=seed,
            deterministic=True, n_jobs=1, verbose=-1),
        "mlp": make_pipeline(
            StandardScaler(),
            MLPRegressor(hidden_layer_sizes=(8,) if quick else (32, 16),
                         max_iter=3000, random_state=seed)),
        "rf": RandomForestRegressor(
            n_estimators=trees, min_samples_leaf=2 if quick else 5,
            random_state=seed, n_jobs=1)}
    models["logistic"].fit(X, y > 0)
    for name in ("ridge", "lightgbm", "mlp", "rf"):
        models[name].fit(X, y)
    return models


def model_scores(models, rows):
    import numpy as np
    if not rows:
        return {name: [] for name in models}
    X = np.asarray([r["features"] for r in rows], dtype=float)
    return {name: (model.predict_proba(X)[:, 1] if name == "logistic"
                   else model.predict(X)).tolist()
            for name, model in models.items()}


def _mean_std(values):
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    return mean, math.sqrt(var) or 1.0


def ensemble_scores(scores, stats):
    """Mean of per-arm z-scores (statistics frozen on the train cohort)."""
    names = sorted(scores)
    return [sum((scores[n][i] - stats[n][0]) / stats[n][1] for n in names)
            / len(names) for i in range(len(scores[names[0]]))]


def _net(rows):
    return sum(r["targets"]["decision_value_usd"] or 0.0 for r in rows)


def pick_threshold(scores, rows):
    """Score cutoff (select score >= t) maximizing validation net.

    math.inf (trade nothing, $0) is always a candidate, so an arm whose
    every selection loses money learns to abstain.
    """
    best_t, best_net = math.inf, 0.0
    for t in sorted(set(scores)):
        net = round(_net([r for s, r in zip(scores, rows) if s >= t]), 2)
        if net > best_net:
            best_t, best_net = t, net
    return best_t, best_net


def select(scores, rows, threshold):
    return [r for s, r in zip(scores, rows) if s >= threshold]


def day_picks(scores, rows):
    """(score, row) of the highest-scored contract per day."""
    best = {}
    for s, r in zip(scores, rows):
        day = r["day"]
        if day not in best or s > best[day][0]:
            best[day] = (s, r)
    return [best[day] for day in sorted(best)]


def tournament_selections(rows, nn, *, quick=False):
    """Deterministic arm -> cohort -> selected rows.

    Single source of truth for every arm's selection, shared by run() and
    the statistical validation module (option_validation), so validation
    can never diverge from the published tournament.
    """
    cohorts = {c: [r for r in rows if r["cohort"] == c] for c in COHORTS}
    refs = reference_rows(rows)
    ref_cohorts = {c: [r for r in refs if r["cohort"] == c] for c in COHORTS}
    selections = {
        "no_trade": {c: [] for c in COHORTS},
        "trade_all_contracts": dict(cohorts),
        "trade_all_reference": dict(ref_cohorts)}
    meta = {name: {} for name in selections}
    width = len(NN_FEATURES)
    selections["frozen_nn_gate"] = {
        c: [r for r in ref_cohorts[c] if r["day"] > nn["train_end"]
            and nn_direction(nn, r["features"][:width]) == r["direction"]]
        for c in ("validation", "holdout")}
    meta["frozen_nn_gate"] = {
        "note": f"scored only after artifact train_end {nn['train_end']}"}
    train_rows = [r for r in cohorts["train"]
                  if r["targets"]["decision_value_usd"] is not None]
    models = train_models(train_rows, quick=quick)
    train_scores = model_scores(models, train_rows)
    stats = {name: _mean_std(train_scores[name]) for name in models}
    val_ref, hold_ref = ref_cohorts["validation"], ref_cohorts["holdout"]
    val_scores = model_scores(models, val_ref)
    hold_scores = model_scores(models, hold_ref)
    val_scores["ensemble"] = ensemble_scores(val_scores, stats)
    hold_scores["ensemble"] = ensemble_scores(hold_scores, stats)
    for name in MODEL_ARMS + ("ensemble",):
        threshold, _ = pick_threshold(val_scores[name], val_ref)
        selections[name] = {
            "validation": select(val_scores[name], val_ref, threshold),
            "holdout": select(hold_scores[name], hold_ref, threshold)}
        meta[name] = {"threshold": (None if threshold == math.inf
                                    else threshold),
                      "threshold_frozen_on": "validation"}
    lgb_val = model_scores({"m": models["lightgbm"]},
                           cohorts["validation"])["m"]
    lgb_hold = model_scores({"m": models["lightgbm"]}, cohorts["holdout"])["m"]
    picks_val = day_picks(lgb_val, cohorts["validation"])
    picks_hold = day_picks(lgb_hold, cohorts["holdout"])
    threshold, _ = pick_threshold([s for s, _ in picks_val],
                                  [r for _, r in picks_val])
    selections["cost_adjusted_selection"] = {
        "validation": [r for s, r in picks_val if s >= threshold],
        "holdout": [r for s, r in picks_hold if s >= threshold]}
    meta["cost_adjusted_selection"] = {
        "threshold": None if threshold == math.inf else threshold,
        "threshold_frozen_on": "validation"}
    return {"selections": selections, "meta": meta, "models": models,
            "cohorts": cohorts, "ref_cohorts": ref_cohorts}


def run(dataset_path, out_path, *, model_path=DEFAULT_MODEL, quick=False,
        log=print):
    dataset_path = Path(dataset_path)
    rows = load_rows(dataset_path)
    nn = json.loads(Path(model_path).read_text(encoding="utf-8"))
    bundle = tournament_selections(rows, nn, quick=quick)
    arms = {name: {"kind": ARM_KINDS[name], **bundle["meta"][name],
                   "cohorts": {c: evaluate(sel)
                               for c, sel in per_cohort.items()}}
            for name, per_cohort in bundle["selections"].items()}
    reference_days = sum(len(v) for v in bundle["ref_cohorts"].values())
    leaderboard = sorted(
        ({"arm": name, "holdout_net_usd": arm["cohorts"]["holdout"]
          ["net_usd"],
          "holdout_n_selected": arm["cohorts"]["holdout"]["n_selected"],
          "holdout_unresolved_selected": arm["cohorts"]["holdout"]
          ["unresolved_selected"]}
         for name, arm in arms.items()),
        key=lambda e: (-e["holdout_net_usd"], e["arm"]))
    result = {
        "schema": "dt-options-tournament-v1", "seed": SEED, "quick": quick,
        "dataset": {"path": str(dataset_path),
                    "sha256": hashlib.sha256(
                        dataset_path.read_bytes()).hexdigest(),
                    "rows": len(rows), "reference_days": reference_days},
        "nn_model_train_end": nn["train_end"],
        "arms": arms, "leaderboard_holdout": leaderboard,
        "promotion_note": "Research artifact only. No arm is promoted here; "
                          "promotion gates are evaluated separately per "
                          "profitability_protocol.json, and any "
                          "unresolved_selected > 0 blocks promotion."}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(out_path)
    log(json.dumps({"rows": len(rows), "reference_days": reference_days,
                    "leaderboard_holdout": leaderboard,
                    "out": str(out_path)}, indent=2))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path,
                        default=Path("results/private/ml_dataset.jsonl"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/private/tournament.json"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--quick", action="store_true",
                        help="small models (tests only)")
    args = parser.parse_args(argv)
    run(args.dataset, args.out, model_path=args.model, quick=args.quick)


if __name__ == "__main__":
    main()
