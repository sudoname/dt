"""Profitability-first, same-opportunity SPY model tournament.

This module deliberately does not place orders or replace the frozen paper
model. It compares an ORB reference, logistic/ridge, LightGBM and a small MLP
on the same first-breakout sessions. Historical P&L below is an underlying
directional return proxy, never option P&L. Promotion requires future,
fee-linked option fills under a separately frozen protocol.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from dataclasses import asdict, dataclass
from pathlib import Path

@dataclass(frozen=True)
class TournamentConfig:
    horizon_minutes: int = 60
    neutral_bps: int = 10
    probability_margin: float = 0.10
    predicted_move_bps: float = 10.0
    underlying_round_trip_cost_bps: float = 10.0
    bootstrap_draws: int = 2000
    bootstrap_seed: int = 20261125


def _direction(probabilities, predicted_return_bps, config):
    down, neutral, up = map(float, probabilities)
    direction = ("call" if up == max(down, neutral, up) and
                 up - down >= config.probability_margin else
                 "put" if down == max(down, neutral, up) and
                 down - up >= config.probability_margin else "abstain")
    if direction == "call" and predicted_return_bps < config.predicted_move_bps:
        return "abstain"
    if direction == "put" and predicted_return_bps > -config.predicted_move_bps:
        return "abstain"
    return direction


def _max_drawdown(values):
    equity = peak = drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def _bootstrap_mean_lower(values, draws, seed):
    if not values:
        return None
    rng = random.Random(seed)
    means = []
    size = len(values)
    for _ in range(draws):
        means.append(sum(values[rng.randrange(size)] for _ in range(size)) / size)
    means.sort()
    return means[max(0, int(0.025 * draws) - 1)]


def profitability_metrics(decisions, config, *, direction_key="direction"):
    """Score decisions without silently dropping abstentions.

    The proxy maps a call to the future SPY return and a put to its negative,
    then subtracts a fixed round-trip bps assumption only when a trade is
    selected. It is useful for rejecting weak signals, not for inferring an
    option's executable profit.
    """
    per_session = []
    selected_values = []
    correct = 0
    for row in decisions:
        direction = row[direction_key]
        actual_return = float(row["actual_return_bps"])
        if direction == "call":
            gross = actual_return
        elif direction == "put":
            gross = -actual_return
        else:
            per_session.append(0.0)
            continue
        net = gross - config.underlying_round_trip_cost_bps
        per_session.append(net)
        selected_values.append(net)
        correct += int((direction == "call" and actual_return > config.neutral_bps) or
                       (direction == "put" and actual_return < -config.neutral_bps))
    selected = len(selected_values)
    total = len(decisions)
    return {
        "sessions": total,
        "selected": selected,
        "abstained": total - selected,
        "coverage": selected / total if total else 0.0,
        "correct_selected": correct,
        "direction_accuracy_selected": correct / selected if selected else None,
        "underlying_net_proxy_total_bps": sum(per_session),
        "underlying_net_proxy_mean_per_session_bps": (
            sum(per_session) / total if total else None),
        "underlying_net_proxy_win_rate_selected": (
            sum(value > 0 for value in selected_values) / selected if selected else None),
        "underlying_net_proxy_max_drawdown_bps": _max_drawdown(per_session),
        "underlying_net_proxy_mean_95pct_lower_bps": _bootstrap_mean_lower(
            per_session, config.bootstrap_draws, config.bootstrap_seed),
        "evidence_boundary": "SPY directional proxy after assumed bps; not option P&L or fills",
    }


def _brier(probabilities, labels):
    total = 0.0
    for probability, label in zip(probabilities, labels):
        total += sum((float(value) - (1.0 if index == label else 0.0)) ** 2
                     for index, value in enumerate(probability))
    return total / len(labels)


def _score(cohort, classifier, regressor, scaler, temperature, adjust, config):
    import numpy as np

    matrix = scaler.transform([row["features"] for row in cohort])
    raw_probabilities = classifier.predict_proba(matrix)
    probabilities = adjust(raw_probabilities, temperature)
    predicted_returns = regressor.predict(matrix)
    decisions = []
    for row, probability, predicted_return in zip(
            cohort, probabilities, predicted_returns):
        decisions.append({
            "day": row["day"],
            "direction": _direction(probability, float(predicted_return), config),
            "baseline": row["baseline"],
            "actual_return_bps": float(row["return_bps"]),
            "actual_label": int(row["label"]),
            "p_down": float(probability[0]),
            "p_neutral": float(probability[1]),
            "p_up": float(probability[2]),
            "predicted_return_bps": float(predicted_return),
        })
    labels = np.asarray([row["label"] for row in cohort])
    result = profitability_metrics(decisions, config)
    result.update({
        "log_loss": float(-np.mean(np.log(
            probabilities[np.arange(len(labels)), labels] + 1e-12))),
        "multiclass_brier": float(_brier(probabilities, labels)),
        "return_mae_bps": float(np.mean(np.abs(
            predicted_returns - np.asarray([row["return_bps"] for row in cohort])))),
        "orb_same_sessions": profitability_metrics(decisions, config,
                                                    direction_key="baseline"),
        "decisions": decisions,
    })
    return result


def _serialize_model(name, classifier, regressor):
    from nn_forecast import _layers

    if name == "logistic_ridge":
        return {
            "classifier": {"coef": classifier.coef_.tolist(),
                           "intercept": classifier.intercept_.tolist()},
            "regressor": {"coef": regressor.coef_.tolist(),
                          "intercept": float(regressor.intercept_)},
        }
    if name == "breakout_mlp":
        return {"classifier": _layers(classifier), "regressor": _layers(regressor)}
    return {
        "classifier_lightgbm": classifier.booster_.model_to_string(),
        "regressor_lightgbm": regressor.booster_.model_to_string(),
    }


def tournament(csv_path, output, artifact_dir, config=TournamentConfig()):
    import numpy as np
    from breakout_benchmark import _temperature, samples
    from lightgbm import LGBMClassifier, LGBMRegressor
    from nn_forecast import FEATURES
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.neural_network import MLPClassifier, MLPRegressor
    from sklearn.preprocessing import StandardScaler

    cohorts = {"train": [], "validation": [], "holdout": []}
    for row in samples(csv_path):
        phase = "train" if row["day"] < "2025-01-01" else (
            "validation" if row["day"] < "2026-01-01" else "holdout")
        cohorts[phase].append(row)
    if min(map(len, cohorts.values())) < 30:
        raise ValueError("too few chronologically separated first-breakout sessions")

    train, validation, holdout = (cohorts[key] for key in
                                  ("train", "validation", "holdout"))
    scaler = StandardScaler().fit([row["features"] for row in train])
    matrix = scaler.transform([row["features"] for row in train])
    labels = [row["label"] for row in train]
    returns = [row["return_bps"] for row in train]
    models = {
        "logistic_ridge": (
            LogisticRegression(max_iter=1000, C=.5, random_state=17).fit(matrix, labels),
            Ridge(alpha=20).fit(matrix, returns)),
        "lightgbm": (
            LGBMClassifier(n_estimators=120, learning_rate=.03, num_leaves=7,
                max_depth=3, min_child_samples=20, reg_alpha=.5, reg_lambda=2.0,
                colsample_bytree=.8, subsample=.8, random_state=23, verbosity=-1).fit(
                    matrix, labels),
            LGBMRegressor(n_estimators=120, learning_rate=.03, num_leaves=7,
                max_depth=3, min_child_samples=20, reg_alpha=.5, reg_lambda=2.0,
                colsample_bytree=.8, subsample=.8, random_state=29, verbosity=-1).fit(
                    matrix, returns)),
        "breakout_mlp": (
            MLPClassifier(hidden_layer_sizes=(12, 6), alpha=.1, max_iter=300,
                early_stopping=True, random_state=17).fit(matrix, labels),
            MLPRegressor(hidden_layer_sizes=(12, 6), alpha=.1, max_iter=300,
                early_stopping=True, random_state=19).fit(matrix, returns)),
    }

    result = {
        "schema": "dt-profitability-tournament-v1",
        "evidence": "same first-breakout SPY sessions; underlying proxy only",
        "source_sha256": hashlib.sha256(Path(csv_path).read_bytes()).hexdigest(),
        "config": asdict(config),
        "cohorts": {key: {"sessions": len(rows), "first": rows[0]["day"],
                          "last": rows[-1]["day"]}
                    for key, rows in cohorts.items()},
        "profitability_priority": "after-cost forward option P&L; abstentions and missed fills are zero",
        "promotion": "blocked; shadow-only until a future protocol has exact fee-linked option fills",
        "models": {},
    }
    artifact_dir = Path(artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    validation_labels = np.asarray([row["label"] for row in validation])
    for name, (classifier, regressor) in models.items():
        if list(classifier.classes_) != [0, 1, 2]:
            raise ValueError(f"{name} training lacked a direction class")
        validation_probability = classifier.predict_proba(scaler.transform(
            [row["features"] for row in validation]))
        temperature, adjust = _temperature(validation_probability, validation_labels)
        artifact = {
            "schema": "dt-profitability-model-v1",
            "name": name,
            "features": list(FEATURES),
            "train_end": train[-1]["day"],
            "validation_end": validation[-1]["day"],
            "temperature": temperature,
            "mean": scaler.mean_.tolist(),
            "scale": scaler.scale_.tolist(),
            "config": asdict(config),
            **_serialize_model(name, classifier, regressor),
        }
        artifact_path = artifact_dir / f"{name}.json"
        artifact_path.write_text(json.dumps(artifact, sort_keys=True,
                                             separators=(",", ":")) + "\n",
                                 encoding="utf-8", newline="\n")
        result["models"][name] = {
            "artifact": str(artifact_path),
            "model_sha256": hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
            "validation": _score(validation, classifier, regressor, scaler,
                                 temperature, adjust, config),
            "holdout": _score(holdout, classifier, regressor, scaler,
                              temperature, adjust, config),
        }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/profitability_tournament.json"))
    parser.add_argument("--artifacts", type=Path,
                        default=Path("models/research/profitability_v1"))
    parser.add_argument("--cost-bps", type=float, default=10.0,
                        help="Round-trip SPY proxy cost; never interpreted as option cost")
    args = parser.parse_args(argv)
    config = TournamentConfig(underlying_round_trip_cost_bps=args.cost_bps)
    report = tournament(args.csv, args.out, args.artifacts, config)
    print(json.dumps({name: {
        "selected": values["holdout"]["selected"],
        "net_proxy_bps": values["holdout"]["underlying_net_proxy_total_bps"],
        "lower_bound_bps": values["holdout"][
            "underlying_net_proxy_mean_95pct_lower_bps"],
    } for name, values in report["models"].items()}, indent=2))


if __name__ == "__main__":
    main()
