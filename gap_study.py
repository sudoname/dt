"""Overnight-gap research study; never touches the frozen forward protocol.

The 1-minute CSV covers regular hours only, so the "gap" here is the prior
session 16:00 close to today's 09:30 open — a proxy for overnight (futures)
direction, not a futures feed. Results are an underlying directional return
proxy after an assumed cost, never option P&L. Promotion stays blocked.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from breakout_benchmark import samples
from nn_forecast import FEATURES, _read_sessions
from profitability_tournament import TournamentConfig, _direction, profitability_metrics

SCHEMA = "dt-gap-study-v1"
FAMILIES = ("logistic_ridge", "breakout_mlp", "lightgbm")


def session_gaps(sessions):
    """Map day -> 10000*ln(open / prior available session close).

    The first available session has no prior close and is excluded; weekends
    and holidays bridge to the previous session automatically.
    """
    gaps = {}
    prior_close = None
    for day in sorted(sessions):
        bars = sessions[day]
        open_today = float(bars[0]["o"])
        if prior_close is not None and prior_close > 0 and open_today > 0:
            gaps[day] = 10000 * math.log(open_today / prior_close)
        prior_close = float(bars[-1]["c"])
    return gaps


def attach_gaps(rows, gaps):
    out = []
    for row in rows:
        gap = gaps.get(row["day"])
        if gap is None:
            continue
        merged = dict(row)
        merged["gap_bps"] = gap
        out.append(merged)
    return out


def gap_samples(csv_path):
    return attach_gaps(samples(csv_path), session_gaps(_read_sessions(csv_path)))


def split_cohorts(rows):
    cohorts = {"train": [], "validation": [], "holdout": []}
    for row in rows:
        phase = "train" if row["day"] < "2025-01-01" else (
            "validation" if row["day"] < "2026-01-01" else "holdout")
        cohorts[phase].append(row)
    if min(map(len, cohorts.values())) < 30:
        raise ValueError("too few gap-matched first-breakout sessions")
    return cohorts


def _quantiles(values, points=(0.25, 0.5, 0.75)):
    data = sorted(values)
    if not data:
        raise ValueError("no values for quantiles")
    out = []
    for q in points:
        position = q * (len(data) - 1)
        low = int(math.floor(position))
        high = int(math.ceil(position))
        out.append(data[low] + (data[high] - data[low]) * (position - low))
    return out


def gap_diagnostics(cohorts):
    """Sign-agreement and quartile diagnostics; quartile edges fit on train only."""
    edges = _quantiles([row["gap_bps"] for row in cohorts["train"]])

    def bucket(gap):
        return sum(gap > edge for edge in edges)

    result = {"gap_quartile_edges_bps_train": edges, "cohorts": {}}
    for name, rows in cohorts.items():
        nonzero = [row for row in rows if row["gap_bps"] != 0]
        breakout_agree = [(row["gap_bps"] > 0) == (row["baseline"] == "call")
                          for row in nonzero]
        resolved = [row for row in nonzero if row["label"] != 1]
        outcome_agree = [(row["gap_bps"] > 0) == (row["label"] == 2)
                         for row in resolved]
        buckets = {}
        for index in range(4):
            returns = [row["return_bps"] for row in rows
                       if bucket(row["gap_bps"]) == index]
            buckets[f"q{index + 1}"] = {
                "sessions": len(returns),
                "mean_return_bps": sum(returns) / len(returns) if returns else None,
            }
        result["cohorts"][name] = {
            "sessions": len(rows),
            "nonzero_gap_sessions": len(nonzero),
            "gap_sign_agrees_with_breakout": (
                sum(breakout_agree) / len(breakout_agree) if breakout_agree else None),
            "resolved_nonzero_sessions": len(resolved),
            "gap_sign_agrees_with_outcome": (
                sum(outcome_agree) / len(outcome_agree) if outcome_agree else None),
            "mean_return_bps_by_train_gap_quartile": buckets,
        }
    return result


def orb_gap_rule(rows, cost_bps):
    """Baseline ORB proxy vs gap-filtered variants on the same sessions."""
    def evaluate(keep):
        nets = []
        for row in rows:
            if not keep(row):
                continue
            gross = (row["return_bps"] if row["baseline"] == "call"
                     else -row["return_bps"])
            nets.append(gross - cost_bps)
        wins = sum(net > 0 for net in nets)
        total = sum(nets)
        return {"sessions": len(rows), "trades": len(nets), "wins": wins,
                "win_rate": wins / len(nets) if nets else None,
                "net_proxy_total_bps": total,
                "net_proxy_mean_per_trade_bps": total / len(nets) if nets else None}

    def opposes(row):
        return ((row["baseline"] == "call" and row["gap_bps"] < 0) or
                (row["baseline"] == "put" and row["gap_bps"] > 0))

    def aligned(row):
        return ((row["baseline"] == "call" and row["gap_bps"] > 0) or
                (row["baseline"] == "put" and row["gap_bps"] < 0))

    result = {"cost_bps": cost_bps,
              "unfiltered": evaluate(lambda row: True),
              "skip_opposing_gap": evaluate(lambda row: not opposes(row)),
              "aligned_only": evaluate(aligned)}
    base = result["unfiltered"]["net_proxy_total_bps"]
    for key in ("skip_opposing_gap", "aligned_only"):
        result[key]["delta_vs_unfiltered_bps"] = (
            result[key]["net_proxy_total_bps"] - base)
    return result


def _variant_feature_names(with_gap):
    return list(FEATURES) + (["gap_bps"] if with_gap else [])


def _variant_features(row, with_gap):
    return list(row["features"]) + ([row["gap_bps"]] if with_gap else [])


def _fit_family(name, matrix, labels, returns):
    # Hyperparameters copied verbatim from profitability_tournament.tournament()
    # (they are inline there, not importable); kept identical so the base
    # variant reproduces the tournament setup.
    if name == "logistic_ridge":
        from sklearn.linear_model import LogisticRegression, Ridge
        return (LogisticRegression(max_iter=1000, C=.5, random_state=17).fit(
                    matrix, labels),
                Ridge(alpha=20).fit(matrix, returns))
    if name == "breakout_mlp":
        from sklearn.neural_network import MLPClassifier, MLPRegressor
        return (MLPClassifier(hidden_layer_sizes=(12, 6), alpha=.1, max_iter=300,
                    early_stopping=True, random_state=17).fit(matrix, labels),
                MLPRegressor(hidden_layer_sizes=(12, 6), alpha=.1, max_iter=300,
                    early_stopping=True, random_state=19).fit(matrix, returns))
    from lightgbm import LGBMClassifier, LGBMRegressor
    return (LGBMClassifier(n_estimators=120, learning_rate=.03, num_leaves=7,
                max_depth=3, min_child_samples=20, reg_alpha=.5, reg_lambda=2.0,
                colsample_bytree=.8, subsample=.8, random_state=23,
                verbosity=-1).fit(matrix, labels),
            LGBMRegressor(n_estimators=120, learning_rate=.03, num_leaves=7,
                max_depth=3, min_child_samples=20, reg_alpha=.5, reg_lambda=2.0,
                colsample_bytree=.8, subsample=.8, random_state=29,
                verbosity=-1).fit(matrix, returns))


def _cohort_score(rows, matrix, classifier, regressor, temperature, adjust, config):
    import numpy as np

    probabilities = adjust(classifier.predict_proba(matrix), temperature)
    predicted = regressor.predict(matrix)
    decisions = [{"day": row["day"],
                  "direction": _direction(probability, float(ret), config),
                  "baseline": row["baseline"],
                  "actual_return_bps": float(row["return_bps"])}
                 for row, probability, ret in zip(rows, probabilities, predicted)]
    labels = np.asarray([row["label"] for row in rows])
    score = profitability_metrics(decisions, config)
    score["direction_accuracy_all"] = float(
        np.mean(probabilities.argmax(axis=1) == labels))
    score["log_loss"] = float(-np.mean(np.log(
        probabilities[np.arange(len(labels)), labels] + 1e-12)))
    return score


def evaluate_variant(cohorts, family, with_gap, config):
    """Fit one family with/without the gap on identical rows; score holdout.

    Fairness controls: the row set is the same for both variants, the scaler
    is refit per variant, and temperature calibration uses validation only.
    """
    import numpy as np
    from breakout_benchmark import _temperature
    from sklearn.preprocessing import StandardScaler

    train, validation, holdout = (cohorts[key] for key in
                                  ("train", "validation", "holdout"))

    def features_of(rows):
        return [_variant_features(row, with_gap) for row in rows]

    scaler = StandardScaler().fit(features_of(train))
    classifier, regressor = _fit_family(
        family, scaler.transform(features_of(train)),
        [row["label"] for row in train], [row["return_bps"] for row in train])
    if list(classifier.classes_) != [0, 1, 2]:
        raise ValueError(f"{family} training lacked a direction class")
    validation_probability = classifier.predict_proba(
        scaler.transform(features_of(validation)))
    temperature, adjust = _temperature(
        validation_probability, np.asarray([row["label"] for row in validation]))
    return {"feature_names": _variant_feature_names(with_gap),
            "temperature": temperature,
            "validation": _cohort_score(
                validation, scaler.transform(features_of(validation)),
                classifier, regressor, temperature, adjust, config),
            "holdout": _cohort_score(
                holdout, scaler.transform(features_of(holdout)),
                classifier, regressor, temperature, adjust, config)}


def _delta(after, before):
    if after is None or before is None:
        return None
    return after - before


def variant_deltas(cohorts, config):
    out = {}
    for family in FAMILIES:
        try:
            base = evaluate_variant(cohorts, family, False, config)
            with_gap = evaluate_variant(cohorts, family, True, config)
        except ImportError:
            out[family] = {"skipped": "dependency unavailable"}
            continue
        out[family] = {"base": base, "with_gap": with_gap, "holdout_delta": {
            "selected": with_gap["holdout"]["selected"] - base["holdout"]["selected"],
            "direction_accuracy_selected": _delta(
                with_gap["holdout"]["direction_accuracy_selected"],
                base["holdout"]["direction_accuracy_selected"]),
            "direction_accuracy_all": _delta(
                with_gap["holdout"]["direction_accuracy_all"],
                base["holdout"]["direction_accuracy_all"]),
            "net_proxy_total_bps": _delta(
                with_gap["holdout"]["underlying_net_proxy_total_bps"],
                base["holdout"]["underlying_net_proxy_total_bps"]),
        }}
    return out


def build_report(rows, *, cost_bps=10.0, now=None, source_sha256=None,
                 include_models=True):
    cohorts = split_cohorts(rows)
    config = TournamentConfig(underlying_round_trip_cost_bps=cost_bps)
    if include_models:
        try:
            models = variant_deltas(cohorts, config)
        except ImportError:
            models = {"skipped": "numpy/scikit-learn unavailable"}
    else:
        models = {"skipped": "disabled"}
    now = now or datetime.now(timezone.utc)
    return {
        "schema": SCHEMA,
        "generated_at_utc": now.isoformat(),
        "evidence": "regular-hours SPY close-to-open gap proxy; no futures feed, options or fills",
        "gap_definition": "10000*ln(09:30 open / prior session 16:00 close)",
        "source_sha256": source_sha256,
        "cost_bps": cost_bps,
        "cohorts": {key: {"sessions": len(values), "first": values[0]["day"],
                          "last": values[-1]["day"]}
                    for key, values in cohorts.items()},
        "diagnostics": gap_diagnostics(cohorts),
        "orb_gap_filter": {key: orb_gap_rule(values, cost_bps)
                           for key, values in cohorts.items()},
        "model_variants": models,
        "promotion": "blocked; research study only, frozen forward protocol unchanged",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/gap_study.json"))
    parser.add_argument("--cost-bps", type=float, default=10.0,
                        help="Round-trip SPY proxy cost; never an option cost")
    args = parser.parse_args(argv)
    report = build_report(
        gap_samples(args.csv), cost_bps=args.cost_bps,
        source_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8",
                   newline="\n")
    tmp.replace(args.out)
    holdout_filter = report["orb_gap_filter"]["holdout"]
    variants = report["model_variants"]
    summary = {
        "holdout_orb": {key: {"trades": holdout_filter[key]["trades"],
                              "win_rate": holdout_filter[key]["win_rate"],
                              "net_proxy_total_bps": holdout_filter[key][
                                  "net_proxy_total_bps"]}
                        for key in ("unfiltered", "skip_opposing_gap",
                                    "aligned_only")},
        "holdout_model_deltas": (variants if "skipped" in variants else
                                 {family: values.get("holdout_delta", values)
                                  for family, values in variants.items()}),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
