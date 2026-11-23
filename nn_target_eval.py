"""Price-only retrospective check of the frozen neural target-aware paper rule."""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from nn_forecast import DEFAULT_MODEL, ET, NeuralForecast, _read_sessions
from paper_service import neural_target_plan


def evaluate(csv_path, model_path=DEFAULT_MODEL):
    model = NeuralForecast(model_path)
    if model.model["horizon_minutes"] != 60 or model.model["neutral_bps"] != 10:
        raise ValueError("target evaluation requires the frozen 60-minute/10-bps model")
    sessions = _read_sessions(csv_path)
    decisions = []
    for day, bars in sorted(sessions.items()):
        if not day.startswith("2026"):
            continue
        high = max(b["h"] for b in bars[:15])
        low = min(b["l"] for b in bars[:15])
        end = next((i for i in range(19, 90, 5)
                    if bars[i]["c"] > high or bars[i]["c"] < low), None)
        if end is None:
            continue
        first = datetime.combine(datetime.fromisoformat(day).date(), time(9, 30), ET)
        signal_at = (first + timedelta(minutes=end + 1)).astimezone(timezone.utc)
        observed = [{**bar, "t": (first + timedelta(minutes=i)).astimezone(
                     timezone.utc).isoformat()} for i, bar in enumerate(bars[:end + 1])]
        forecast = model.predict(observed, signal_at, signal_at.isoformat())
        target_plan = neural_target_plan(forecast, signal_at.isoformat())
        direction = target_plan["direction"]
        future = bars[end + 1:end + 61]
        reached = (any(b["h"] >= target_plan["target_spy_price"] for b in future)
                   if direction == "call" else
                   any(b["l"] <= target_plan["target_spy_price"] for b in future)
                   if direction == "put" else None)
        actual_bps = 10000 * math.log(bars[end + 60]["c"] / bars[end]["c"])
        actual = "call" if actual_bps > 10 else "put" if actual_bps < -10 else "neutral"
        decisions.append({"day": day, "baseline": "call" if bars[end]["c"] > high else "put",
                          "neural": direction, "abstain_reason": target_plan.get("forecast_error"),
                          "signal_spy_close": bars[end]["c"],
                          "predicted_spy_price_60m": forecast["predicted_spy_price"],
                          "predicted_return_bps": forecast["predicted_return_bps"],
                          "actual_return_bps_60m": actual_bps,
                          "actual_direction_60m": actual, "target_touched_by_ohlc": reached})
    selected = [d for d in decisions if d["neural"] != "abstain"]
    return {"evidence": "SPY minute OHLC only; signal close proxies for unavailable live entry quote; "
                        "target touch is NOT a fill or option profit",
            "model_sha256": model.sha256,
            "model": "60-minute/10-bps frozen artifact; 0.10 probability margin and >=10-bps target move",
            "holdout": "2026-01-01 through 2026-03-13; inspected exploratory holdout",
            "breakout_sessions": len(decisions), "selected": len(selected),
            "abstained": len(decisions) - len(selected),
            "direction_matches_baseline": sum(d["neural"] == d["baseline"] for d in selected),
            "direction_correct_at_60m": sum(d["neural"] == d["actual_direction_60m"]
                                            for d in selected),
            "baseline_correct_same_sessions": sum(d["baseline"] == d["actual_direction_60m"]
                                                  for d in selected),
            "targets_touched_by_ohlc_within_60m": sum(d["target_touched_by_ohlc"]
                                                     for d in selected),
            "abstain_reasons": dict(Counter(d["abstain_reason"] for d in decisions
                                             if d["neural"] == "abstain")),
            "decisions": decisions,
            "promotion": "blocked; no option quotes, fills, fees, or untouched future evaluation"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--out", type=Path, default=Path("results/nn_target_eval.json"))
    args = parser.parse_args(argv)
    report = evaluate(args.csv, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "decisions"}, indent=2))


if __name__ == "__main__":
    main()
