"""Overnight-gap research study; never touches the frozen forward protocol.

The regular-hours CSV gives a close-to-open "gap" proxy; the optional
pre-market CSV (fetch_premarket.py) adds real 04:00-09:29 ET extended-hours
features. Everything here is an underlying directional return proxy after an
assumed cost, never option P&L. Promotion stays blocked.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from breakout_benchmark import samples
from nn_forecast import ET, FEATURES, _read_sessions
from profitability_tournament import TournamentConfig, _direction, profitability_metrics

SCHEMA = "dt-gap-study-v3"
FAMILIES = ("logistic_ridge", "breakout_mlp", "lightgbm")
PREMARKET_KEYS = ("pm_gap_bps", "pm_trend_bps", "pm_range_bps")
SMA_WINDOWS = (20, 50)
SMA_KEYS = tuple(f"dist_sma{window}_bps" for window in SMA_WINDOWS)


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


def read_premarket(csv_path):
    """Map ET day -> ascending 04:00-09:29 ET bars from the pre-market CSV."""
    days = defaultdict(list)
    with Path(csv_path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            start = datetime.strptime(row["iminu"], "%Y%m%d%H%M%S").replace(
                tzinfo=timezone.utc)
            local = start.astimezone(ET)
            minute = local.hour * 60 + local.minute
            if not 4 * 60 <= minute < 9 * 60 + 30:
                continue
            days[local.date().isoformat()].append({
                "minute": minute, "o": float(row["popn"]), "h": float(row["phgh"]),
                "l": float(row["plow"]), "c": float(row["pcls"]),
                "v": float(row["pvol"])})
    return {day: sorted(bars, key=lambda bar: bar["minute"])
            for day, bars in days.items()}


def _prior_closes(sessions):
    out = {}
    prior = None
    for day in sorted(sessions):
        if prior is not None and prior > 0:
            out[day] = prior
        prior = float(sessions[day][-1]["c"])
    return out


def premarket_features(premarket_days, sessions):
    """Per-day pre-market features, all known strictly before 09:30 ET.

    pm_gap_bps: prior regular-session close to the last pre-market price.
    pm_trend_bps: last pre-market price vs the last bar at/before 08:30 ET
    (None when no bar trades after the anchor).
    pm_range_bps: full pre-market high/low range.
    """
    priors = _prior_closes(sessions)
    out = {}
    for day, bars in premarket_days.items():
        prior_close = priors.get(day)
        if prior_close is None or not bars:
            continue
        last = bars[-1]
        anchor = None
        for bar in bars:
            if bar["minute"] <= 8 * 60 + 30:
                anchor = bar
        high = max(bar["h"] for bar in bars)
        low = min(bar["l"] for bar in bars)
        if min(last["c"], high, low) <= 0:
            continue
        out[day] = {
            "pm_gap_bps": 10000 * math.log(last["c"] / prior_close),
            "pm_trend_bps": (10000 * math.log(last["c"] / anchor["c"])
                             if anchor is not None and anchor is not last and
                             anchor["c"] > 0 else None),
            "pm_range_bps": 10000 * math.log(high / low),
            "pm_minutes": len(bars),
        }
    return out


def attach_premarket(rows, premarket):
    """Keep rows whose day has complete pre-market features (trend included)."""
    out = []
    for row in rows:
        values = premarket.get(row["day"])
        if not values or values["pm_trend_bps"] is None:
            continue
        merged = dict(row)
        merged.update(values)
        out.append(merged)
    return out


def sma_features(sessions, windows=SMA_WINDOWS):
    """Map day -> distance of the prior close from daily SMAs, in bps.

    Uses only closes of sessions strictly before the day, so every value is
    known at the prior 16:00 ET close; days without enough history are omitted.
    """
    days = sorted(sessions)
    closes = [float(sessions[day][-1]["c"]) for day in days]
    out = {}
    for index, day in enumerate(days):
        if index < max(windows):
            continue
        prior = closes[:index]
        if prior[-1] <= 0:
            continue
        values = {}
        for window in windows:
            sma = sum(prior[-window:]) / window
            if sma <= 0:
                values = None
                break
            values[f"dist_sma{window}_bps"] = 10000 * math.log(prior[-1] / sma)
        if values:
            out[day] = values
    return out


def attach_features(rows, mapping):
    """Keep rows whose day appears in mapping; merge its feature dict in."""
    out = []
    for row in rows:
        values = mapping.get(row["day"])
        if not values:
            continue
        merged = dict(row)
        merged.update(values)
        out.append(merged)
    return out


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


def gap_diagnostics(cohorts, key="gap_bps"):
    """Sign-agreement and quartile diagnostics; quartile edges fit on train only."""
    edges = _quantiles([row[key] for row in cohorts["train"]])

    def bucket(gap):
        return sum(gap > edge for edge in edges)

    result = {"signal": key, "gap_quartile_edges_bps_train": edges, "cohorts": {}}
    for name, rows in cohorts.items():
        nonzero = [row for row in rows if row[key] != 0]
        breakout_agree = [(row[key] > 0) == (row["baseline"] == "call")
                          for row in nonzero]
        resolved = [row for row in nonzero if row["label"] != 1]
        outcome_agree = [(row[key] > 0) == (row["label"] == 2)
                         for row in resolved]
        buckets = {}
        for index in range(4):
            returns = [row["return_bps"] for row in rows
                       if bucket(row[key]) == index]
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


def orb_gap_rule(rows, cost_bps, key="gap_bps"):
    """Baseline ORB proxy vs signal-filtered variants on the same sessions."""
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
        return ((row["baseline"] == "call" and row[key] < 0) or
                (row["baseline"] == "put" and row[key] > 0))

    def aligned(row):
        return ((row["baseline"] == "call" and row[key] > 0) or
                (row["baseline"] == "put" and row[key] < 0))

    result = {"cost_bps": cost_bps, "signal": key,
              "unfiltered": evaluate(lambda row: True),
              "skip_opposing_gap": evaluate(lambda row: not opposes(row)),
              "aligned_only": evaluate(aligned)}
    base = result["unfiltered"]["net_proxy_total_bps"]
    for variant in ("skip_opposing_gap", "aligned_only"):
        result[variant]["delta_vs_unfiltered_bps"] = (
            result[variant]["net_proxy_total_bps"] - base)
    return result


def _variant_feature_names(extra_keys=()):
    return list(FEATURES) + list(extra_keys)


def _variant_features(row, extra_keys=()):
    return list(row["features"]) + [row[key] for key in extra_keys]


def _fit_family(name, matrix, labels, returns):
    # Hyperparameters copied verbatim from profitability_tournament.tournament()
    # (they are inline there, not importable); kept identical so the base
    # variant reproduces the tournament setup.
    # lightgbm must load before scikit-learn: on Windows, letting sklearn/scipy
    # load their OpenMP runtime first makes every subsequent lib_lightgbm
    # Dataset call die with an access violation.
    from lightgbm import LGBMClassifier, LGBMRegressor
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


def evaluate_variant(cohorts, family, extra_keys, config):
    """Fit one family with/without extra signals on identical rows.

    Fairness controls: the row set is the same for both variants, the scaler
    is refit per variant, and temperature calibration uses validation only.
    """
    import numpy as np
    from breakout_benchmark import _temperature
    from sklearn.preprocessing import StandardScaler

    train, validation, holdout = (cohorts[key] for key in
                                  ("train", "validation", "holdout"))

    def features_of(rows):
        return [_variant_features(row, extra_keys) for row in rows]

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
    return {"feature_names": _variant_feature_names(extra_keys),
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


def variant_deltas(cohorts, config, extra_keys=("gap_bps",)):
    out = {}
    for family in FAMILIES:
        try:
            base = evaluate_variant(cohorts, family, (), config)
            with_gap = evaluate_variant(cohorts, family, extra_keys, config)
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


def _models_or_skip(cohorts, config, extra_keys, include_models):
    if not include_models:
        return {"skipped": "disabled"}
    try:
        return variant_deltas(cohorts, config, extra_keys)
    except ImportError:
        return {"skipped": "numpy/scikit-learn unavailable"}


def build_report(rows, *, cost_bps=10.0, now=None, source_sha256=None,
                 include_models=True, premarket_rows=None,
                 premarket_sha256=None, sma_rows=None):
    cohorts = split_cohorts(rows)
    config = TournamentConfig(underlying_round_trip_cost_bps=cost_bps)
    now = now or datetime.now(timezone.utc)
    report = {
        "schema": SCHEMA,
        "generated_at_utc": now.isoformat(),
        "evidence": "SPY close-to-open gap proxy, daily SMA regime distances and optional pre-market bars; no futures feed, options or fills",
        "gap_definition": "10000*ln(09:30 open / prior session 16:00 close)",
        "source_sha256": source_sha256,
        "cost_bps": cost_bps,
        "cohorts": {key: {"sessions": len(values), "first": values[0]["day"],
                          "last": values[-1]["day"]}
                    for key, values in cohorts.items()},
        "diagnostics": gap_diagnostics(cohorts),
        "orb_gap_filter": {key: orb_gap_rule(values, cost_bps)
                           for key, values in cohorts.items()},
        "model_variants": _models_or_skip(cohorts, config, ("gap_bps",),
                                          include_models),
        "promotion": "blocked; research study only, frozen forward protocol unchanged",
    }
    if premarket_rows is not None:
        pm_cohorts = split_cohorts(premarket_rows)
        report["premarket"] = {
            "definition": "04:00-09:29 ET bars; pm_gap vs prior close, pm_trend from the 08:30 anchor, pm_range high/low",
            "source_sha256": premarket_sha256,
            "rows": len(premarket_rows),
            "rows_dropped_without_premarket": len(rows) - len(premarket_rows),
            "pm_minutes_mean": (sum(row["pm_minutes"] for row in premarket_rows) /
                                len(premarket_rows)),
            "cohorts": {key: {"sessions": len(values), "first": values[0]["day"],
                              "last": values[-1]["day"]}
                        for key, values in pm_cohorts.items()},
            "diagnostics": {key: gap_diagnostics(pm_cohorts, key=key)
                            for key in ("pm_gap_bps", "pm_trend_bps")},
            "orb_filters": {key: {name: orb_gap_rule(values, cost_bps, key=key)
                                  for name, values in pm_cohorts.items()}
                            for key in ("pm_gap_bps", "pm_trend_bps")},
            "model_variants": _models_or_skip(pm_cohorts, config,
                                              PREMARKET_KEYS, include_models),
        }
    if sma_rows is not None:
        sma_cohorts = split_cohorts(sma_rows)
        report["sma_regime"] = {
            "definition": "prior daily close vs SMA of prior 20/50 daily closes, bps; known at the prior 16:00 ET close",
            "rows": len(sma_rows),
            "rows_dropped_without_history": len(rows) - len(sma_rows),
            "cohorts": {key: {"sessions": len(values), "first": values[0]["day"],
                              "last": values[-1]["day"]}
                        for key, values in sma_cohorts.items()},
            "diagnostics": {key: gap_diagnostics(sma_cohorts, key=key)
                            for key in SMA_KEYS},
            "orb_filters": {key: {name: orb_gap_rule(values, cost_bps, key=key)
                                  for name, values in sma_cohorts.items()}
                            for key in SMA_KEYS},
            "model_variants": _models_or_skip(sma_cohorts, config, SMA_KEYS,
                                              include_models),
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path,
                        default=Path("results/research/gap_study.json"))
    parser.add_argument("--cost-bps", type=float, default=10.0,
                        help="Round-trip SPY proxy cost; never an option cost")
    parser.add_argument("--premarket-csv", type=Path, default=None,
                        help="Optional frozen pre-market CSV from fetch_premarket.py")
    args = parser.parse_args(argv)
    sessions = _read_sessions(args.csv)
    rows = gap_samples(args.csv)
    sma_rows = attach_features(rows, sma_features(sessions))
    premarket_rows = None
    premarket_sha256 = None
    if args.premarket_csv:
        premarket = premarket_features(read_premarket(args.premarket_csv),
                                       sessions)
        premarket_rows = attach_premarket(rows, premarket)
        premarket_sha256 = hashlib.sha256(
            args.premarket_csv.read_bytes()).hexdigest()
    report = build_report(
        rows, cost_bps=args.cost_bps,
        source_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest(),
        premarket_rows=premarket_rows, premarket_sha256=premarket_sha256,
        sma_rows=sma_rows)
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
    if "premarket" in report:
        premarket = report["premarket"]
        pm_variants = premarket["model_variants"]
        summary["premarket"] = {
            "rows": premarket["rows"],
            "rows_dropped_without_premarket":
                premarket["rows_dropped_without_premarket"],
            "pm_minutes_mean": premarket["pm_minutes_mean"],
            "holdout_orb": {
                key: {name: {"trades": stats[name]["trades"],
                             "win_rate": stats[name]["win_rate"],
                             "net_proxy_total_bps":
                                 stats[name]["net_proxy_total_bps"]}
                      for name in ("unfiltered", "skip_opposing_gap",
                                   "aligned_only")}
                for key, stats in ((key, premarket["orb_filters"][key]["holdout"])
                                   for key in ("pm_gap_bps", "pm_trend_bps"))},
            "holdout_model_deltas": (pm_variants if "skipped" in pm_variants else
                                     {family: values.get("holdout_delta", values)
                                      for family, values in pm_variants.items()}),
        }
    if "sma_regime" in report:
        regime = report["sma_regime"]
        sma_variants = regime["model_variants"]
        summary["sma_regime"] = {
            "rows": regime["rows"],
            "rows_dropped_without_history":
                regime["rows_dropped_without_history"],
            "holdout_orb": {
                key: {name: {"trades": stats[name]["trades"],
                             "win_rate": stats[name]["win_rate"],
                             "net_proxy_total_bps":
                                 stats[name]["net_proxy_total_bps"]}
                      for name in ("unfiltered", "skip_opposing_gap",
                                   "aligned_only")}
                for key, stats in ((key, regime["orb_filters"][key]["holdout"])
                                   for key in SMA_KEYS)},
            "holdout_model_deltas": (sma_variants if "skipped" in sma_variants
                                     else {family: values.get("holdout_delta",
                                                              values)
                                           for family, values
                                           in sma_variants.items()}),
        }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
