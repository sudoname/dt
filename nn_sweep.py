"""Fixed 2x2 research grid on the same first-breakout SPY holdout sessions.

This is underlying-only exploratory research. It cannot promote a paper model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from nn_forecast import DEFAULT_MODEL, train

GRID = ((30, 5), (30, 10), (60, 5), (60, 10))


def summarize(report):
    rows = report["orb_decisions"]
    selected = [r for r in rows if r["neural"] != "abstain"]
    assert len({r["day"] for r in rows}) == len(rows)
    def accuracy(data, field):
        return sum(r[field] == r["actual"] for r in data) / len(data) if data else None
    return {
        "horizon_minutes": report["horizon_minutes"],
        "neutral_bps": report["neutral_bps"],
        "model_sha256": report["model_sha256"],
        "breakout_sessions": len(rows),
        "selected": len(selected),
        "abstained": len(rows) - len(selected),
        "neural_calls": sum(r["neural"] == "call" for r in selected),
        "neural_puts": sum(r["neural"] == "put" for r in selected),
        "disagrees_with_baseline": sum(r["neural"] != r["baseline"] for r in selected),
        "selected_actual_classes": dict(Counter(r["actual"] for r in selected)),
        "neural_correct": sum(r["neural"] == r["actual"] for r in selected),
        "baseline_correct_on_selected": sum(r["baseline"] == r["actual"] for r in selected),
        "neural_accuracy_selected": accuracy(selected, "neural"),
        "baseline_accuracy_selected": accuracy(selected, "baseline"),
        "baseline_accuracy_all": accuracy(rows, "baseline"),
        "holdout_all_endpoint_accuracy": report["holdout_accuracy"],
        "holdout_all_endpoint_majority_accuracy": report["majority_class_accuracy"],
        "holdout_return_mae_bps": report["holdout_return_mae_bps"],
        "holdout_zero_return_mae_bps": report["zero_return_mae_bps"],
    }


def sweep(csv_path, root, out):
    original_hash = hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest()
    variants = []
    decisions = {}
    for horizon, neutral_bps in GRID:
        tag = f"{horizon}m_{neutral_bps}bps"
        model = root / "models" / "research" / f"spy_mlp_{tag}.json"
        detail = root / "results" / "research" / f"spy_mlp_{tag}_validation.json"
        report = train(csv_path, model, detail, horizon=horizon, neutral_bps=neutral_bps)
        variants.append({**summarize(report), "model_path": str(model.relative_to(root)),
                         "detail_path": str(detail.relative_to(root))})
        decisions[tag] = {r["day"] for r in report["orb_decisions"]}
    if len({frozenset(days) for days in decisions.values()}) != 1:
        raise ValueError("model variants did not use identical breakout sessions")
    if hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest() != original_hash:
        raise ValueError("frozen paper artifact changed during research sweep")
    result = {
        "evidence": "SPY minute-bar direction and return only; no option quotes, fills, fees or P&L",
        "holdout": "2026-01-01 through 2026-03-13; this 2x2 grid is exploratory and has now been inspected",
        "training": "2024 full sessions; 2025 validation/calibration, fixed random seeds and 0.10 direction margin",
        "frozen_paper_model_sha256": original_hash,
        "breakout_days_identical": True,
        "variants": variants,
        "promotion": "blocked; require new untouched future paired option fills and after-cost outcomes",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--out", type=Path, default=Path("results/nn_horizon_threshold_sweep.json"))
    args = parser.parse_args(argv)
    result = sweep(args.csv, args.root, args.out)
    print(json.dumps(result["variants"], indent=2))


if __name__ == "__main__":
    main()
