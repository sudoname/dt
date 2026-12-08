"""Frozen SPY MLP forecast; pure-Python inference, no broker access.

Training uses completed 1-minute bars through the decision only. The output
is a SPY return/price forecast, never a fabricated option price or fill.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
FEATURES = ("r1_bps", "r5_bps", "r15_bps", "r20_bps", "range_bps",
            "close_vs_open_bps", "close_vs_high_bps", "close_vs_low_bps",
            "volume_ratio_5_15", "minute_of_window")
HORIZON = 60
NEUTRAL_BPS = 10
DEFAULT_MODEL = Path(__file__).resolve().parent / "models" / "spy_mlp_60m.json"


def features(bars, end):
    """Bars are consecutive session minutes; end is the last completed bar."""
    if end < 19 or len(bars) <= end or any(not math.isfinite(float(b["c"])) or
                                             float(b["c"]) <= 0 for b in bars[:end + 1]):
        raise ValueError("incomplete decision-time bars")
    price = float(bars[end]["c"])
    high = max(float(b["h"]) for b in bars[:15])
    low = min(float(b["l"]) for b in bars[:15])
    first = float(bars[0]["o"])
    volume_early = sum(float(b.get("v", 0)) for b in bars[:15]) / 15
    volume_recent = sum(float(b.get("v", 0)) for b in bars[end - 4:end + 1]) / 5
    if min(high, low, first) <= 0:
        raise ValueError("invalid opening range")
    v = [10000 * math.log(price / float(bars[end - d]["c"])) for d in (1, 5, 15, 19)]
    v += [10000 * math.log(high / low), 10000 * math.log(price / first),
          10000 * math.log(price / high), 10000 * math.log(price / low),
          min(volume_recent / max(volume_early, 1), 20), (end - 19) / 70]
    return v


def _network(x, layers):
    for i, layer in enumerate(layers):
        x = [sum(a * w for a, w in zip(x, weights)) + bias
             for weights, bias in zip(layer["weights"], layer["biases"])]
        if i < len(layers) - 1:
            x = [max(0.0, n) for n in x]
    return x


def _softmax(values):
    peak = max(values)
    exp = [math.exp(v - peak) for v in values]
    return [v / sum(exp) for v in exp]


class ForecastUnavailable(ValueError):
    pass


class NeuralForecast:
    def __init__(self, path=DEFAULT_MODEL):
        path = Path(path)
        self.model = json.loads(path.read_text(encoding="utf-8"))
        # Windows may check out the same JSON with CRLF. Hash the canonical
        # artifact so model identity is identical across operating systems.
        canonical = json.dumps(self.model, sort_keys=True, separators=(",", ":")) + "\n"
        self.sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if (self.model.get("schema") != "spy-mlp-v1" or
                self.model.get("features") != list(FEATURES) or
                self.model.get("horizon_minutes") not in (30, 60) or
                self.model.get("neutral_bps") not in (5, 10) or
                self.model.get("classes") != ["down", "neutral", "up"]):
            raise ForecastUnavailable("neural artifact schema mismatch")

    def predict(self, bars, now, signal_at):
        decision = datetime.fromisoformat(signal_at.replace("Z", "+00:00"))
        if decision.tzinfo is None or decision > now or now.date() <= datetime.fromisoformat(
                self.model["train_end"]).date():
            raise ForecastUnavailable("forecast unavailable at this decision time")
        first = datetime.combine(decision.astimezone(ET).date(), time(9, 30), ET)
        end = int((decision - first.astimezone(timezone.utc)).total_seconds() // 60) - 1
        by_index = {}
        for bar in bars:
            start = datetime.fromisoformat(str(bar["t"]).replace("Z", "+00:00"))
            index = int((start - first.astimezone(timezone.utc)).total_seconds() // 60)
            if 0 <= index <= end and start + timedelta(minutes=1) <= decision:
                by_index[index] = bar
        if end < 19 or not all(i in by_index for i in range(end + 1)):
            raise ForecastUnavailable("decision-time bars missing")
        values = features([by_index[i] for i in range(end + 1)], end)
        means, scales = self.model["mean"], self.model["scale"]
        z = [(v - m) / s for v, m, s in zip(values, means, scales)]
        logits = _network(z, self.model["classifier"])
        probabilities = _softmax([v / self.model["temperature"] for v in logits])
        return_bps = _network(z, self.model["regressor"])[0]
        spot = float(by_index[end]["c"])
        qlow, qhigh = self.model["validation_residual_bps_10_90"]
        return {"available": True, "model_sha256": self.sha256,
                "horizon_minutes": self.model["horizon_minutes"],
                "neutral_bps": self.model["neutral_bps"],
                "as_of": signal_at, "spot": spot, "p_down": probabilities[0],
                "p_neutral": probabilities[1], "p_up": probabilities[2],
                "predicted_return_bps": return_bps,
                "predicted_spy_price": spot * math.exp(return_bps / 10000),
                "spy_price_range_10_90": [spot * math.exp((return_bps + q) / 10000)
                                          for q in (qlow, qhigh)]}


def neural_direction(forecast, margin=.10):
    p = [forecast["p_down"], forecast["p_neutral"], forecast["p_up"]]
    if p[2] == max(p) and p[2] - p[0] >= margin:
        return "call"
    if p[0] == max(p) and p[0] - p[2] >= margin:
        return "put"
    return "abstain"


def _layers(model):
    return [{"weights": weights.T.tolist(), "biases": biases.tolist()}
            for weights, biases in zip(model.coefs_, model.intercepts_)]


def _read_sessions(path):
    days = defaultdict(dict)
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            local = datetime.strptime(row["iminu"], "%Y%m%d%H%M%S").replace(
                tzinfo=timezone.utc).astimezone(ET)
            index = local.hour * 60 + local.minute - 570
            if 0 <= index < 390:
                days[local.date().isoformat()][index] = {"o": float(row["popn"]),
                    "h": float(row["phgh"]), "l": float(row["plow"]),
                    "c": float(row["pcls"]), "v": float(row["pvol"])}
    return {day: [rows[i] for i in range(390)] for day, rows in days.items()
            if len(rows) == 390 and all(i in rows for i in range(390))}


def train(path, model_path, report_path, *, horizon=HORIZON, neutral_bps=NEUTRAL_BPS):
    if horizon not in (30, 60) or neutral_bps not in (5, 10):
        raise ValueError("only the prespecified 30/60-minute and 5/10-bps grid is supported")
    # Training dependency is optional for inference and for the paper service.
    import numpy as np
    # lightgbm (when present) must load before sklearn: on Windows, letting
    # sklearn/scipy load their OpenMP runtime first makes later lib_lightgbm
    # calls elsewhere in the process die with an access violation.
    try:
        import lightgbm  # noqa: F401
    except ImportError:
        pass
    import sklearn
    from sklearn.neural_network import MLPClassifier, MLPRegressor
    from sklearn.preprocessing import StandardScaler
    days = _read_sessions(path)
    cohorts = {"train": ([], [], []), "validation": ([], [], []), "holdout": ([], [], [])}
    for day, bars in sorted(days.items()):
        cohort = "train" if day < "2025-01-01" else "validation" if day < "2026-01-01" else "holdout"
        for end in range(19, 90, 5):
            ret = 10000 * math.log(bars[end + horizon]["c"] / bars[end]["c"])
            label = 0 if ret < -neutral_bps else 2 if ret > neutral_bps else 1
            cohorts[cohort][0].append(features(bars, end))
            cohorts[cohort][1].append(label)
            cohorts[cohort][2].append(ret)
    if min(len(cohorts[c][0]) for c in cohorts) < 100:
        raise ValueError("insufficient chronologically separated SPY sessions")
    x, y, returns = cohorts["train"]
    scaler = StandardScaler().fit(x)
    X = scaler.transform(x)
    classifier = MLPClassifier(hidden_layer_sizes=(12, 6), activation="relu",
                               alpha=.02, max_iter=180, early_stopping=True,
                               n_iter_no_change=12, random_state=17).fit(X, y)
    regressor = MLPRegressor(hidden_layer_sizes=(12, 6), activation="relu",
                             alpha=.02, max_iter=180, early_stopping=True,
                             n_iter_no_change=12, random_state=19).fit(X, returns)
    if list(classifier.classes_) != [0, 1, 2]:
        raise ValueError("training lacked a direction class")
    val_x, val_y, val_ret = cohorts["validation"]
    val_prob = classifier.predict_proba(scaler.transform(val_x))
    temperatures = [.75, 1.0, 1.25, 1.5, 2.0, 3.0]
    def calibrated(prob, temperature):
        logits = np.log(np.maximum(prob, 1e-12)) / temperature
        out = np.exp(logits - logits.max(axis=1, keepdims=True))
        return out / out.sum(axis=1, keepdims=True)
    temperature = min(temperatures, key=lambda t: -np.mean(np.log(
        calibrated(val_prob, t)[np.arange(len(val_y)), val_y] + 1e-12)))
    val_residual = np.asarray(val_ret) - regressor.predict(scaler.transform(val_x))
    artifact = {"schema": "spy-mlp-v1", "features": list(FEATURES),
        "classes": ["down", "neutral", "up"], "horizon_minutes": horizon,
        "neutral_bps": neutral_bps, "train_end": "2024-12-31",
        "validation_end": "2025-12-31", "input_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "sklearn_version": sklearn.__version__, "temperature": temperature,
        "validation_residual_bps_10_90": np.quantile(val_residual, [.1, .9]).tolist(),
        "mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
        "classifier": _layers(classifier), "regressor": _layers(regressor)}
    model_path = Path(model_path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    model_path.write_text(json.dumps(artifact, sort_keys=True, separators=(",", ":")) + "\n",
                          newline="\n")
    hold_x, hold_y, hold_ret = cohorts["holdout"]
    hold_prob = calibrated(classifier.predict_proba(scaler.transform(hold_x)), temperature)
    hold_pred = regressor.predict(scaler.transform(hold_x))
    orb_sessions = []
    for day, bars in sorted(days.items()):
        if day < "2026-01-01":
            continue
        high = max(b["h"] for b in bars[:15])
        low = min(b["l"] for b in bars[:15])
        end = next((i for i in range(19, 90, 5)
                    if bars[i]["c"] > high or bars[i]["c"] < low), None)
        if end is None:
            continue
        ret = 10000 * math.log(bars[end + horizon]["c"] / bars[end]["c"])
        prob = calibrated(classifier.predict_proba(
            scaler.transform([features(bars, end)])), temperature)[0]
        direction = neural_direction({"p_down": prob[0], "p_neutral": prob[1],
                                      "p_up": prob[2]})
        actual = "call" if ret > neutral_bps else "put" if ret < -neutral_bps else "neutral"
        baseline = "call" if bars[end]["c"] > high else "put"
        orb_sessions.append({"day": day, "neural": direction, "baseline": baseline,
                             "actual": actual, "forward_return_bps": ret,
                             "p_down": float(prob[0]), "p_neutral": float(prob[1]),
                             "p_up": float(prob[2])})
    selected = [r for r in orb_sessions if r["neural"] != "abstain"]
    report = {"evidence": "SPY underlying direction/return only; no option quotes or fills",
        "horizon_minutes": horizon, "neutral_bps": neutral_bps,
        "orb_decisions": orb_sessions,
        "input_sha256": artifact["input_sha256"], "model_sha256": NeuralForecast(model_path).sha256,
        "train_rows": len(x), "validation_rows": len(val_x), "holdout_rows": len(hold_x),
        "train_end": artifact["train_end"], "validation_end": artifact["validation_end"],
        "holdout_end": max(d for d in days if d >= "2026-01-01"),
        "holdout_accuracy": float(np.mean(hold_prob.argmax(axis=1) == hold_y)),
        "majority_class_accuracy": float(max(np.mean(np.asarray(hold_y) == c) for c in range(3))),
        "holdout_logloss": float(-np.mean(np.log(hold_prob[np.arange(len(hold_y)), hold_y] + 1e-12))),
        "holdout_return_mae_bps": float(np.mean(np.abs(hold_pred - hold_ret))),
        "zero_return_mae_bps": float(np.mean(np.abs(hold_ret))),
        "holdout_10_90_coverage": float(np.mean((np.asarray(hold_ret) >= hold_pred +
            artifact["validation_residual_bps_10_90"][0]) & (np.asarray(hold_ret) <= hold_pred +
            artifact["validation_residual_bps_10_90"][1]))),
        "orb_holdout_sessions": len(orb_sessions),
        "orb_neural_selected_sessions": len(selected),
        "orb_neural_direction_accuracy_when_selected": (
            sum(r["neural"] == r["actual"] for r in selected) / len(selected)
            if selected else None),
        "orb_baseline_direction_accuracy_on_neural_selected": (
            sum(r["baseline"] == r["actual"] for r in selected) / len(selected)
            if selected else None),
        "orb_baseline_direction_accuracy_all": (
            sum(r["baseline"] == r["actual"] for r in orb_sessions) / len(orb_sessions)
            if orb_sessions else None)}
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--report", type=Path, default=Path("results/nn_spy_validation.json"))
    parser.add_argument("--horizon", type=int, choices=(30, 60), default=HORIZON)
    parser.add_argument("--neutral-bps", type=int, choices=(5, 10), default=NEUTRAL_BPS)
    args = parser.parse_args()
    print(json.dumps(train(args.csv, args.model, args.report,
                           horizon=args.horizon, neutral_bps=args.neutral_bps), indent=2))
