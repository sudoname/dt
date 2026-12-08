"""Offline research on normalized quote-replay outcomes, never broker orders.

Input JSON array: one row per opportunity/contract, with opportunity_id,
decision_at, feature_at, outcome_at (ISO timestamps with offsets), features
(numeric array), net_usd (after all modeled costs), state (filled,
missed_fill, abstain, unresolved), and baseline (bool). Filled means simulated
quote execution, not a broker fill. abstain means an entry screen (spread or
premium cap) blocked the trade on fully observed quotes and is worth exactly
$0; unresolved means the captured quote path has a gap and blocks completeness.
Input producer must enforce quote freshness, size, fees and contract identity;
this module does not infer missing quotes.
"""
import argparse
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

def stamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t

def prepare(rows, train_end, validation_end):
    a, b = stamp(train_end), stamp(validation_end)
    if a >= b:
        raise ValueError("invalid split")
    groups = defaultdict(list)
    for r in rows:
        d, f, o = (stamp(r[k]) for k in ("decision_at", "feature_at", "outcome_at"))
        if not f <= d < o:
            raise ValueError("temporal leakage or invalid outcome")
        if not r["features"] or not all(math.isfinite(float(x)) for x in r["features"]):
            raise ValueError("invalid features")
        if r["state"] not in ("filled", "missed_fill", "abstain", "unresolved"):
            raise ValueError("unknown state")
        if r["state"] == "filled" and not math.isfinite(float(r["net_usd"])):
            raise ValueError("invalid net")
        groups[r["opportunity_id"]].append(r)
    cohorts = {"train": [], "validation": [], "holdout": []}
    purged = 0
    for group in groups.values():
        dates = {stamp(r["decision_at"]) for r in group}
        if len(dates) != 1 or sum(bool(r["baseline"]) for r in group) != 1:
            raise ValueError("opportunity must have one timestamp and one baseline")
        d = dates.pop()
        end = max(stamp(r["outcome_at"]) for r in group)
        phase = "train" if d < a else "validation" if d < b else "holdout"
        if (phase == "train" and end >= a) or (phase == "validation" and end >= b):
            purged += 1
            continue
        cohorts[phase].append(group)
    for groups in cohorts.values():
        groups.sort(key=lambda g: stamp(g[0]["decision_at"]))
    return cohorts, purged

def value(r):
    if r["state"] == "unresolved":
        return None
    if r["state"] in ("missed_fill", "abstain"):
        return 0.0
    return float(r["net_usd"])

def evaluate(groups, predict):
    from profitability_tournament import _max_drawdown, _bootstrap_mean_lower
    daily = defaultdict(float)
    unresolved = selected = abstained = 0
    for group in groups:
        row = predict(group)
        selected += row is not None
        abstained += row is not None and row["state"] == "abstain"
        v = value(row) if row is not None else 0.0
        day = stamp(group[0]["decision_at"]).date().isoformat()
        daily[day] += 0.0 if v is None else v
        unresolved += v is None
    vals = [daily[k] for k in sorted(daily)]
    complete = bool(groups) and unresolved == 0
    return {"opportunities": len(groups), "selected": selected,
            "entry_screen_abstentions": abstained,
            "unresolved": unresolved, "net_usd": sum(vals) if complete else None,
            "mean_per_opportunity": sum(vals)/len(groups) if complete else None,
            "daily_bootstrap_lower": _bootstrap_mean_lower(vals, 2000, 17) if complete else None,
            "drawdown_daily": _max_drawdown(vals) if complete else None}

def run(rows, train_end, validation_end):
    # lightgbm must be imported before scikit-learn: on Windows, letting
    # sklearn/scipy load their OpenMP runtime first makes every subsequent
    # lib_lightgbm Dataset call die with an access violation.
    from lightgbm import LGBMRegressor
    from sklearn.linear_model import Ridge, LogisticRegression
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    cohorts, purged = prepare(rows, train_end, validation_end)
    train = [r for g in cohorts["train"] for r in g if value(r) is not None]
    if len(cohorts["train"]) < 60 or len(train) < 60 or not cohorts["validation"] or not cohorts["holdout"]:
        return {"status": "insufficient_data", "promotion": "blocked", "purged": purged}
    models = {"ridge": make_pipeline(StandardScaler(), Ridge(alpha=20)),
              "mlp": make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(12,6), alpha=.1, random_state=17, max_iter=300)),
              "lightgbm": LGBMRegressor(n_estimators=120, max_depth=3, num_leaves=7, random_state=17, verbosity=-1)}
    arms = {"reference": lambda g: next(r for r in g if r["baseline"]), "no_trade": lambda g: None}
    X = [r["features"] for r in train]
    probabilities = {}
    for label, y in (("profit", [int(value(r)>0) for r in train]), ("fill_proxy", [int(r["state"]=="filled") for r in train])):
        if len(set(y)) == 2:
            probabilities[label] = make_pipeline(StandardScaler(), LogisticRegression(C=.5, max_iter=1000)).fit(X,y)
    for name, model in models.items():
        model.fit([r["features"] for r in train], [value(r) for r in train])
        def choose(g, model=model):
            scores = model.predict([r["features"] for r in g])
            i = max(range(len(g)), key=lambda i: scores[i])
            return g[i] if scores[i] > 0 else None
        arms[name] = choose
    calibration = {}
    for label, model in probabilities.items():
        calibration[label] = {}
        for phase in ("validation", "holdout"):
            observed = [r for g in cohorts[phase] for r in g if value(r) is not None]
            if observed:
                p = model.predict_proba([r["features"] for r in observed])[:,1]
                y = [int(value(r)>0) if label=="profit" else int(r["state"]=="filled") for r in observed]
                calibration[label][phase] = {"rows":len(y), "brier":float(sum((a-b)**2 for a,b in zip(p,y))/len(y)), "mean_probability":float(sum(p)/len(p)), "observed_rate":sum(y)/len(y)}
    return {"probability_diagnostics":calibration, "status": "research_only", "promotion": "blocked", "purged": purged,
            "evidence": "normalized simulated option outcomes; not broker fills",
            "unresolved_training_rows": sum(value(r) is None for g in cohorts["train"] for r in g),
            "arms": {name: {phase: evaluate(cohorts[phase], fn) for phase in ("validation", "holdout")} for name, fn in arms.items()}}

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--train-end", required=True)
    p.add_argument("--validation-end", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    result = run(json.loads(a.input.read_text()), a.train_end, a.validation_end)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2)+"\n")
