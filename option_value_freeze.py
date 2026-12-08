"""Freeze the tournament's LightGBM value arm into a single artifact.

Phase 9 of the profitability work order: before any prospective shadow
cohort may start, the winning research arm (lightgbm, holdout +$231.59,
NOT statistically significant -- see results/private/validation.json)
must exist as one frozen, hash-addressed artifact whose behaviour is
verified against the published tournament.

This script retrains the arm exactly as option_tournament does (same
dataset, same train cohort, same constructor, same seed), then

1. verifies the dataset file hash matches results/private/tournament.json;
2. re-derives the validation-frozen threshold and hard-verifies it, and
   the resulting holdout evaluation, against the committed tournament
   numbers (any drift aborts -- nothing is written);
3. extracts the native LightGBM booster and round-trips it through
   ``lightgbm.Booster(model_str=...)``, proving the serialized text
   reproduces the sklearn wrapper's scores and the identical holdout
   selection;
4. writes models/research/options_value_v1.json as the canonical JSON
   string (sort_keys, compact separators, trailing newline) so the
   file-bytes SHA-256 equals the canonical-object SHA-256 used by
   research_forecast.py and the shadow runner.

The artifact never grants trading permission: options_shadow_protocol.json
(mode shadow_decisions_only, paper_order_authorized false) governs use.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from option_ml_dataset import FEATURE_NAMES
from option_tournament import (COHORTS, SEED, evaluate, load_rows,
                               model_scores, pick_threshold, reference_rows,
                               select, train_models)

DATASET = Path("results/private/ml_dataset.jsonl")
TOURNAMENT = Path("results/private/tournament.json")
OUT = Path("models/research/options_value_v1.json")
SELECTION_RULE = (
    "Each session, take the ORB capture plan's reference contract: among "
    "planned contracts whose right matches the plan direction (C for call, "
    "P for put), the minimum of (days_to_expiry, abs_strike_distance_bps, "
    "symbol). Score its 17 decision-time features with the booster; trade "
    "only if predicted decision_value_usd >= threshold, else abstain.")


def canonical_sha256(obj):
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n"
    return canonical, hashlib.sha256(canonical.encode()).hexdigest()


def freeze(dataset_path=DATASET, tournament_path=TOURNAMENT, out_path=OUT,
           *, log=print):
    import lightgbm  # noqa: F401  must load before sklearn on Windows
    import numpy as np

    dataset_path, out_path = Path(dataset_path), Path(out_path)
    dataset_sha = hashlib.sha256(dataset_path.read_bytes()).hexdigest()
    tournament = json.loads(Path(tournament_path).read_text(encoding="utf-8"))
    if tournament["dataset"]["sha256"] != dataset_sha:
        raise SystemExit("dataset hash does not match tournament.json; "
                         "refusing to freeze against unverified data")

    rows = load_rows(dataset_path)
    cohorts = {c: [r for r in rows if r["cohort"] == c] for c in COHORTS}
    refs = reference_rows(rows)
    ref_cohorts = {c: [r for r in refs if r["cohort"] == c] for c in COHORTS}
    train_rows = [r for r in cohorts["train"]
                  if r["targets"]["decision_value_usd"] is not None]
    model = train_models(train_rows, seed=SEED)["lightgbm"]

    val_ref, hold_ref = ref_cohorts["validation"], ref_cohorts["holdout"]
    val_scores = model_scores({"lightgbm": model}, val_ref)["lightgbm"]
    threshold, validation_net = pick_threshold(val_scores, val_ref)
    published = tournament["arms"]["lightgbm"]
    if (None if math.isinf(threshold) else threshold) \
            != published["threshold"]:
        raise SystemExit("re-derived threshold differs from tournament.json")
    if math.isinf(threshold):
        raise SystemExit("threshold is +inf (arm abstains everywhere); "
                         "nothing worth freezing")

    hold_scores = model_scores({"lightgbm": model}, hold_ref)["lightgbm"]
    holdout_eval = evaluate(select(hold_scores, hold_ref, threshold))
    if holdout_eval != published["cohorts"]["holdout"]:
        raise SystemExit("re-derived holdout evaluation differs from "
                         "tournament.json; refusing to freeze")

    booster_str = model.booster_.model_to_string()
    booster = lightgbm.Booster(model_str=booster_str)
    X_hold = np.asarray([r["features"] for r in hold_ref], dtype=float)
    roundtrip = booster.predict(X_hold)
    drift = float(np.max(np.abs(roundtrip - np.asarray(hold_scores))))
    if drift > 1e-9:
        raise SystemExit(f"booster round-trip drift {drift}")
    if [s >= threshold for s in roundtrip.tolist()] \
            != [s >= threshold for s in hold_scores]:
        raise SystemExit("booster round-trip changes the holdout selection")

    artifact = {
        "schema": "dt-options-value-model-v1",
        "kind": "lightgbm_booster",
        "target": "decision_value_usd",
        "features": list(FEATURE_NAMES),
        "booster": booster_str,
        "threshold": threshold,
        "threshold_frozen_on": "validation",
        "selection_rule": SELECTION_RULE,
        "dataset_sha256": dataset_sha,
        "train_end": "2024-12-31",
        "validation_end": "2025-12-31",
        "seed": SEED,
        "validation_net_usd": validation_net,
        "holdout_reference": {
            "n_selected": holdout_eval["n_selected"],
            "net_usd": holdout_eval["net_usd"]},
    }
    canonical, sha = canonical_sha256(artifact)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(canonical, encoding="utf-8", newline="\n")
    log(json.dumps({"artifact": str(out_path), "sha256": sha,
                    "threshold": threshold,
                    "validation_net_usd": validation_net,
                    "holdout_reference": artifact["holdout_reference"],
                    "roundtrip_max_abs_drift": drift}, indent=2))
    return sha


if __name__ == "__main__":
    freeze()
