"""Pure decision wrapper for separately frozen profitability research models.

Logistic/ridge and MLP artifacts run without training dependencies. LightGBM
artifacts require the optional LightGBM runtime. Every provider exposes the
same 60-minute SPY target contract used by the paper service.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from nn_forecast import FEATURES, ForecastUnavailable, _network, _softmax, features


ET = ZoneInfo("America/New_York")
SAFE_NAME = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


class ResearchForecast:
    def __init__(self, path):
        path = Path(path)
        self.model = json.loads(path.read_text(encoding="utf-8"))
        canonical = json.dumps(self.model, sort_keys=True, separators=(",", ":")) + "\n"
        self.sha256 = hashlib.sha256(canonical.encode()).hexdigest()
        self.name = str(self.model.get("name") or "")
        config = self.model.get("config") or {}
        if (self.model.get("schema") != "dt-profitability-model-v1" or
                not SAFE_NAME.fullmatch(self.name) or
                self.model.get("features") != list(FEATURES) or
                config.get("horizon_minutes") != 60 or
                config.get("neutral_bps") != 10):
            raise ForecastUnavailable("profitability research artifact schema mismatch")
        self.config = config
        self.classifier = self.regressor = None
        if self.name == "lightgbm":
            try:
                from lightgbm import Booster
                self.classifier = Booster(model_str=self.model["classifier_lightgbm"])
                self.regressor = Booster(model_str=self.model["regressor_lightgbm"])
            except (ImportError, KeyError, ValueError) as exc:
                raise ForecastUnavailable("LightGBM research artifact unavailable") from exc
        elif self.name not in {"logistic_ridge", "breakout_mlp"}:
            raise ForecastUnavailable("unsupported profitability research model")

    def _raw_prediction(self, scaled):
        if self.name == "logistic_ridge":
            classifier = self.model["classifier"]
            logits = [sum(value * weight for value, weight in zip(scaled, weights)) + bias
                      for weights, bias in zip(classifier["coef"], classifier["intercept"])]
            probabilities = _softmax(logits)
            regressor = self.model["regressor"]
            predicted = sum(value * weight for value, weight in
                            zip(scaled, regressor["coef"])) + regressor["intercept"]
        elif self.name == "breakout_mlp":
            probabilities = _softmax(_network(scaled, self.model["classifier"]))
            predicted = _network(scaled, self.model["regressor"])[0]
        else:
            probabilities = [float(value) for value in self.classifier.predict([scaled])[0]]
            predicted = float(self.regressor.predict([scaled])[0])
        temperature = float(self.model["temperature"])
        calibrated = _softmax([math.log(max(value, 1e-12)) / temperature
                               for value in probabilities])
        return calibrated, float(predicted)

    def predict(self, bars, now, signal_at):
        decision = datetime.fromisoformat(str(signal_at).replace("Z", "+00:00"))
        if decision.tzinfo is None or decision > now:
            raise ForecastUnavailable("invalid research forecast decision time")
        first = datetime.combine(decision.astimezone(ET).date(), time(9, 30), ET)
        end = int((decision - first.astimezone(timezone.utc)).total_seconds() // 60) - 1
        by_index = {}
        for bar in bars:
            start = datetime.fromisoformat(str(bar["t"]).replace("Z", "+00:00"))
            index = int((start - first.astimezone(timezone.utc)).total_seconds() // 60)
            if 0 <= index <= end and start + timedelta(minutes=1) <= decision:
                by_index[index] = bar
        if end < 19 or not all(index in by_index for index in range(end + 1)):
            raise ForecastUnavailable("decision-time bars missing")
        values = features([by_index[index] for index in range(end + 1)], end)
        scaled = [(value - mean) / scale for value, mean, scale in
                  zip(values, self.model["mean"], self.model["scale"])]
        probability, predicted_return = self._raw_prediction(scaled)
        spot = float(by_index[end]["c"])
        return {
            "available": True,
            "strategy": self.name,
            "model_sha256": self.sha256,
            "horizon_minutes": 60,
            "neutral_bps": 10,
            "as_of": signal_at,
            "spot": spot,
            "p_down": probability[0],
            "p_neutral": probability[1],
            "p_up": probability[2],
            "predicted_return_bps": predicted_return,
            "predicted_spy_price": spot * math.exp(predicted_return / 10000),
        }
