"""Shadow-mode decision runner for the frozen options value arm.

Phase 9 of the profitability work order: record prospective, decision-time
trade/abstain calls for the frozen LightGBM value artifact
(models/research/options_value_v1.json) WITHOUT placing any order of any
kind. Governance lives in options_shadow_protocol.json: this module refuses
to run unless that protocol says mode == "shadow_decisions_only" and
paper_order_authorized is false, and it verifies the artifact's canonical
SHA-256 against the protocol before scoring anything.

Per captured ORB session (option_capture_plans), the runner reproduces the
tournament's reference-contract rule, rebuilds the exact 17 decision-time
features of option_ml_dataset.contract_features from data available at the
signal minute (SIP SPY bars up to the signal bar; pre-signal option bars for
the reference contract only), scores the booster, and appends ONE idempotent
evidence row (component "scanner", kind "shadow_value_decision",
event_id "shadow_value:{candidate_id}:{artifact_sha[:12]}").

Honesty rules:
- a transient fetch failure DEFERS the candidate (nothing is appended, so
  the idempotent ledger cannot freeze a wrong outcome);
- structurally missing decision-time data is recorded as action
  "unresolved" with no score and no fabricated features -- unresolved
  outcomes block promotion per the protocol;
- absent pre-signal option bars are NOT unresolved: (0, 0.0, 0.0) is the
  legitimate training-distribution value from option_ml_dataset.

This module contains no order endpoint and never will; activation of paper
orders requires a separate, explicitly authorized protocol.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from forward_capture import Ledger
from historical_options_acquire import DATA, _get, fetch_option_series
from option_execution_sim import _ts
from option_ml_dataset import (FEATURE_NAMES, contract_features, parse_occ,
                               signal_bar_index)

ET = ZoneInfo("America/New_York")
PROTOCOL = Path("options_shadow_protocol.json")
KIND = "shadow_value_decision"
ARM = "options_value_v1"


def load_protocol(path=PROTOCOL):
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    if (protocol.get("schema") != "dt-options-shadow-protocol-v1"
            or protocol.get("mode") != "shadow_decisions_only"
            or protocol.get("paper_order_authorized") is not False
            or protocol.get("live_order_authorized") is not False):
        raise RuntimeError("options_shadow_protocol.json does not authorize "
                           "shadow-only operation; refusing to run")
    return protocol


def load_artifact(path, *, expected_sha256):
    """Parse, hash-verify, and rebuild the frozen booster."""
    import lightgbm
    artifact = json.loads(Path(path).read_text(encoding="utf-8"))
    canonical = json.dumps(artifact, sort_keys=True,
                           separators=(",", ":")) + "\n"
    sha = hashlib.sha256(canonical.encode()).hexdigest()
    if sha != expected_sha256:
        raise ValueError("artifact sha256 mismatch: refusing to score")
    if artifact.get("schema") != "dt-options-value-model-v1":
        raise ValueError("unknown artifact schema")
    if artifact.get("features") != list(FEATURE_NAMES):
        raise ValueError("artifact feature list differs from runtime "
                         "FEATURE_NAMES")
    if not isinstance(artifact.get("threshold"), (int, float)) \
            or math.isinf(artifact["threshold"]):
        raise ValueError("artifact threshold is not a finite number")
    booster = lightgbm.Booster(model_str=artifact["booster"])
    return {"artifact": artifact, "booster": booster, "sha256": sha}


def reference_contract(symbols, direction, day, spot):
    """Tournament reference rule: direction-matched right, then minimal
    (days_to_expiry, abs_strike_distance_bps, symbol). Pure; no quotes."""
    want = "C" if direction == "call" else "P"
    best = None
    for symbol in symbols:
        expiry, right, strike = parse_occ(symbol)
        if right != want:
            continue
        key = (float((expiry - date.fromisoformat(day)).days),
               round(abs(10000 * math.log(strike / spot)), 6), symbol)
        if best is None or key < best[0]:
            best = (key, symbol)
    return None if best is None else best[1]


def decide(bundle, plan, symbol, spy_bars, option_bars):
    """Pure decision for one session. Never fabricates missing inputs."""
    import numpy as np
    artifact = bundle["artifact"]
    base = {"schema": "dt-shadow-value-decision-v1", "arm": ARM,
            "mode": "shadow_decisions_only",
            "artifact_sha256": bundle["sha256"],
            "paper_order_authorized": False,
            "day": plan["day"], "signal_at": plan["signal_at"],
            "direction": plan["direction"], "symbol": symbol,
            "threshold_usd": artifact["threshold"]}
    if symbol is None:
        return {**base, "action": "abstain",
                "reason": "no_direction_matched_contract"}
    end = signal_bar_index(plan)
    if len(spy_bars) <= end or any(b is None for b in spy_bars[:end + 1]):
        return {**base, "action": "unresolved",
                "reason": "features_unavailable:incomplete decision-time "
                          "SPY bars"}
    try:
        feats = [round(v, 6) for v in
                 contract_features(symbol, plan, spy_bars[:end + 1],
                                   option_bars)]
    except ValueError as exc:
        return {**base, "action": "unresolved",
                "reason": f"features_unavailable:{exc}"}
    score = float(bundle["booster"].predict(
        np.asarray([feats], dtype=float))[0])
    action = "trade" if score >= artifact["threshold"] else "abstain"
    return {**base, "action": action,
            "reason": None if action == "trade" else "score_below_threshold",
            "score_usd": round(score, 6), "features": feats}


def fetch_spy_session_bars(key, secret, plan, *, transport=None):
    """SIP 1-minute SPY bars from the open through the signal minute,
    mapped to positional session-minute slots (index = ET h*60+m-570)."""
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
               "Accept": "application/json"}
    slots, page_token = [None] * 390, None
    while True:
        params = {"symbols": "SPY", "timeframe": "1Min", "feed": "sip",
                  "adjustment": "raw", "limit": 10000, "sort": "asc",
                  "start": plan["session_open_utc"],
                  "end": plan["signal_at"]}
        if page_token:
            params["page_token"] = page_token
        url = DATA + "/v2/stocks/bars?" + urllib.parse.urlencode(params)
        payload = _get(url, headers, transport)
        for bar in (payload.get("bars") or {}).get("SPY") or []:
            stamp = _ts(bar["t"]).astimezone(ET)
            index = stamp.hour * 60 + stamp.minute - 570
            if stamp.date().isoformat() == plan["day"] and 0 <= index < 390:
                slots[index] = {k: float(bar[k]) for k in "ohlcv"}
        page_token = payload.get("next_page_token")
        if not page_token:
            return slots


def _option_bars(raw):
    return [{"t": _ts(b["t"]), "c": float(b["c"])} for b in raw]


def plan_context(candidate_id, plan_json):
    day = candidate_id.split(":")[1]
    open_et = datetime(*map(int, day.split("-")), 9, 30, tzinfo=ET)
    return {"day": day,
            "session_open_utc": open_et.astimezone(timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "signal_at": plan_json["signal_at"],
            "spot": float(plan_json["spot_at_selection"]),
            "direction": plan_json["signal"]["direction"],
            "symbols": [c["symbol"]
                        for c in plan_json.get("contracts") or []]}


def run(db_path, *, protocol_path=PROTOCOL, key=None, secret=None,
        transport=None, log=print):
    protocol = load_protocol(protocol_path)
    artifact_path = Path(protocol_path).parent / protocol["artifact_path"]
    bundle = load_artifact(artifact_path,
                           expected_sha256=protocol["artifact_sha256"])
    key = key or os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = (secret or os.getenv("ALPACA_SECRET_KEY")
              or os.getenv("APCA_API_SECRET_KEY"))
    ledger = Ledger(db_path)
    counts = {"decided": 0, "already_recorded": 0,
              "skipped_pre_cohort": 0, "deferred_fetch_error": 0}
    try:
        try:
            plans = ledger.db.execute(
                "SELECT candidate_id, plan_json FROM option_capture_plans "
                "ORDER BY candidate_id").fetchall()
        except Exception as exc:
            if "no such table" not in str(exc):
                raise
            plans = []
        done = {row[0] for row in ledger.db.execute(
            "SELECT event_id FROM evidence WHERE kind=?", (KIND,))}
        for candidate_id, blob in plans:
            event_id = f"shadow_value:{candidate_id}:{bundle['sha256'][:12]}"
            if event_id in done:
                counts["already_recorded"] += 1
                continue
            plan = plan_context(candidate_id, json.loads(blob))
            if plan["day"] < protocol["cohort_start"]:
                counts["skipped_pre_cohort"] += 1
                continue
            symbol = reference_contract(plan["symbols"], plan["direction"],
                                        plan["day"], plan["spot"])
            if symbol is None:
                decision = decide(bundle, plan, None, [], [])
            else:
                try:
                    spy_bars = fetch_spy_session_bars(
                        key, secret, plan, transport=transport)
                    option_bars = _option_bars(fetch_option_series(
                        key, secret, "bars", [symbol],
                        start=plan["session_open_utc"],
                        end=plan["signal_at"],
                        transport=transport)[symbol])
                except Exception as exc:  # defer: retried on the next run
                    counts["deferred_fetch_error"] += 1
                    log(f"defer {candidate_id}: {exc}")
                    continue
                decision = decide(bundle, plan, symbol, spy_bars,
                                  option_bars)
            ledger.append("scanner", KIND, decision,
                          candidate_id=candidate_id,
                          source="option_value_shadow",
                          source_at=plan["signal_at"], event_id=event_id)
            counts["decided"] += 1
    finally:
        ledger.close()
    log(json.dumps(counts))
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True,
                        help="option evidence sqlite (capture plans + "
                             "evidence ledger)")
    parser.add_argument("--protocol", type=Path, default=PROTOCOL)
    args = parser.parse_args(argv)
    run(args.db, protocol_path=args.protocol)


if __name__ == "__main__":
    main()
