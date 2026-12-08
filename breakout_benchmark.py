"""One first-breakout SPY example per session; simple vs neural research baselines.

The 2026 holdout has been inspected. Results remain exploratory and price-only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from nn_forecast import FEATURES, _layers, _read_sessions, features, neural_direction

HORIZON = 60
NEUTRAL_BPS = 10


def samples(path):
    rows = []
    for day, bars in sorted(_read_sessions(path).items()):
        high = max(b["h"] for b in bars[:15])
        low = min(b["l"] for b in bars[:15])
        end = next((i for i in range(19, 90, 5)
                    if bars[i]["c"] > high or bars[i]["c"] < low), None)
        if end is None:
            continue
        ret = 10000 * math.log(bars[end + HORIZON]["c"] / bars[end]["c"])
        rows.append({"day": day, "features": features(bars, end), "return_bps": ret,
                     "label": 0 if ret < -NEUTRAL_BPS else 2 if ret > NEUTRAL_BPS else 1,
                     "spot": bars[end]["c"], "baseline": "call" if
                     bars[end]["c"] > high else "put",
                     "future_high": max(b["h"] for b in bars[end + 1:end + 61]),
                     "future_low": min(b["l"] for b in bars[end + 1:end + 61])})
    return rows


def _temperature(prob, labels):
    import numpy as np
    temperatures = (.75, 1.0, 1.25, 1.5, 2.0, 3.0)
    def adjust(p, t):
        logits = np.log(np.maximum(p, 1e-12)) / t
        values = np.exp(logits - logits.max(axis=1, keepdims=True))
        return values / values.sum(axis=1, keepdims=True)
    chosen = min(temperatures, key=lambda t: -float(np.mean(np.log(
        adjust(prob, t)[np.arange(len(labels)), labels] + 1e-12))))
    return chosen, adjust


def _score(cohort, classifier, regressor, scaler, temperature, adjust):
    import numpy as np
    x = scaler.transform([r["features"] for r in cohort])
    p = adjust(classifier.predict_proba(x), temperature)
    predicted = regressor.predict(x)
    decisions = []
    for row, prob, ret in zip(cohort, p, predicted):
        direction = neural_direction({"p_down": prob[0], "p_neutral": prob[1],
                                      "p_up": prob[2]})
        if (direction == "call" and ret < NEUTRAL_BPS or
                direction == "put" and ret > -NEUTRAL_BPS):
            direction = "abstain"
        target = row["spot"] * math.exp(float(ret) / 10000)
        touched = (row["future_high"] >= target if direction == "call" else
                   row["future_low"] <= target if direction == "put" else None)
        decisions.append({"day": row["day"], "baseline": row["baseline"],
            "actual": ("down", "neutral", "up")[row["label"]],
            "actual_return_bps": row["return_bps"],
            "p_down": float(prob[0]), "p_neutral": float(prob[1]), "p_up": float(prob[2]),
            "predicted_return_bps": float(ret), "target_spy_price": target,
            "direction": direction, "target_touched_by_ohlc": touched})
    selected = [r for r in decisions if r["direction"] != "abstain"]
    def correct(key):
        return sum(d[key] == ("call" if d["actual"] == "up" else
            "put" if d["actual"] == "down" else "neutral") for d in selected)
    labels = np.asarray([r["label"] for r in cohort])
    return {"sessions": len(cohort), "selected": len(selected),
            "neural_correct_selected": correct("direction"),
            "orb_correct_same_selected": correct("baseline"),
            "different_directions": sum(d["direction"] != d["baseline"] for d in selected),
            "targets_touched_by_ohlc": sum(d["target_touched_by_ohlc"] for d in selected),
            "all_direction_accuracy": float(np.mean(p.argmax(axis=1) == labels)),
            "majority_class_accuracy": max(Counter(labels).values()) / len(labels),
            "log_loss": float(-np.mean(np.log(p[np.arange(len(labels)), labels] + 1e-12))),
            "return_mae_bps": float(np.mean(np.abs(predicted -
                                  np.asarray([r["return_bps"] for r in cohort])))),
            "zero_return_mae_bps": float(np.mean(np.abs(
                                  [r["return_bps"] for r in cohort]))),
            "decisions": decisions}


def benchmark(csv_path, output, artifact_dir):
    import numpy as np
    # lightgbm (when present) must load before sklearn: on Windows, letting
    # sklearn/scipy load their OpenMP runtime first makes later lib_lightgbm
    # calls elsewhere in the process die with an access violation.
    try:
        import lightgbm  # noqa: F401
    except ImportError:
        pass
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.neural_network import MLPClassifier, MLPRegressor
    from sklearn.preprocessing import StandardScaler
    cohorts = {"train": [], "validation": [], "holdout": []}
    for row in samples(csv_path):
        cohort = "train" if row["day"] < "2025-01-01" else (
            "validation" if row["day"] < "2026-01-01" else "holdout")
        cohorts[cohort].append(row)
    if min(len(x) for x in cohorts.values()) < 30:
        raise ValueError("too few independent first-breakout sessions")
    train, validation, holdout = (cohorts[c] for c in ("train", "validation", "holdout"))
    scaler = StandardScaler().fit([r["features"] for r in train])
    X = scaler.transform([r["features"] for r in train])
    y = [r["label"] for r in train]
    returns = [r["return_bps"] for r in train]
    models = {
        "logistic_ridge": (LogisticRegression(max_iter=1000, C=.5, random_state=17).fit(X, y),
                           Ridge(alpha=20).fit(X, returns)),
        "breakout_mlp": (MLPClassifier(hidden_layer_sizes=(12, 6), alpha=.1,
            max_iter=300, early_stopping=True, random_state=17).fit(X, y),
            MLPRegressor(hidden_layer_sizes=(12, 6), alpha=.1, max_iter=300,
                         early_stopping=True, random_state=19).fit(X, returns))
    }
    result = {"evidence": "first-breakout SPY price-only research, no option quotes or fills",
        "source_sha256": hashlib.sha256(Path(csv_path).read_bytes()).hexdigest(),
        "horizon_minutes": HORIZON, "neutral_bps": NEUTRAL_BPS,
        "cohorts": {k: {"sessions": len(v), "first": v[0]["day"],
                        "last": v[-1]["day"]} for k, v in cohorts.items()},
        "holdout_inspected": True, "promotion": "blocked; new forward option fill evidence required",
        "models": {}}
    artifact_dir.mkdir(parents=True, exist_ok=True)
    for name, (classifier, regressor) in models.items():
        if list(classifier.classes_) != [0, 1, 2]:
            raise ValueError("a direction class was absent from training")
        val_prob = classifier.predict_proba(scaler.transform(
            [r["features"] for r in validation]))
        temp, adjust = _temperature(val_prob, np.asarray([r["label"] for r in validation]))
        artifact = {"schema": "spy-breakout-research-v1", "name": name,
            "features": list(FEATURES), "train_end": train[-1]["day"],
            "validation_end": validation[-1]["day"], "horizon_minutes": 60,
            "neutral_bps": 10, "temperature": temp, "mean": scaler.mean_.tolist(),
            "scale": scaler.scale_.tolist(),
            "classifier": (_layers(classifier) if name == "breakout_mlp" else
                           {"coef": classifier.coef_.tolist(),
                            "intercept": classifier.intercept_.tolist()}),
            "regressor": (_layers(regressor) if name == "breakout_mlp" else
                          {"coef": regressor.coef_.tolist(),
                           "intercept": float(regressor.intercept_)})}
        path = artifact_dir / (name + ".json")
        path.write_text(json.dumps(artifact, sort_keys=True, separators=(",", ":")) +
                        "\n", newline="\n")
        result["models"][name] = {"artifact": str(path),
            "model_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "validation": _score(validation, classifier, regressor, scaler, temp, adjust),
            "holdout": _score(holdout, classifier, regressor, scaler, temp, adjust)}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path, default=Path("results/breakout_benchmark.json"))
    parser.add_argument("--artifacts", type=Path, default=Path("models/research/breakout"))
    args = parser.parse_args(argv)
    report = benchmark(args.csv, args.out, args.artifacts)
    print(json.dumps({k: {phase: {metric: r[phase][metric] for metric in
        ("sessions", "selected", "neural_correct_selected", "orb_correct_same_selected",
         "return_mae_bps")} for phase in ("validation", "holdout")}
        for k, r in report["models"].items()}, indent=2))


if __name__ == "__main__":
    main()
