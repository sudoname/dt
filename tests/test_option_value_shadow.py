import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path

import lightgbm  # noqa: F401  must load before sklearn on Windows
import numpy as np

import option_tournament
from option_value_freeze import canonical_sha256
from option_value_shadow import (decide, load_artifact, load_protocol,
                                 reference_contract, run)

SPOT = 700.0
DAY = "2026-12-08"


def _vec(symbol, day=DAY, spot=SPOT):
    from option_ml_dataset import FEATURE_NAMES, parse_occ
    from datetime import date
    expiry, _right, strike = parse_occ(symbol)
    feats = [0.0] * len(FEATURE_NAMES)
    feats[FEATURE_NAMES.index("days_to_expiry")] = float(
        (expiry - date.fromisoformat(day)).days)
    feats[FEATURE_NAMES.index("abs_strike_distance_bps")] = round(
        abs(10000 * math.log(strike / spot)), 6)
    return feats


def _row(symbol, direction="call"):
    return {"symbol": symbol, "direction": direction, "day": DAY,
            "features": _vec(symbol)}


def _spy_bars(n=30):
    bars = []
    for i in range(n):
        c = SPOT + 0.1 * i
        bars.append({"o": c - 0.05, "h": c + 0.1, "l": c - 0.1,
                     "c": c, "v": 1000.0 + i})
    return bars


def _plan():
    return {"day": DAY, "session_open_utc": "2026-12-08T14:30:00Z",
            "signal_at": "2026-12-08T15:00:00Z", "spot": SPOT,
            "direction": "call"}


class ShadowValueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from option_ml_dataset import FEATURE_NAMES
        rng = np.random.default_rng(7)
        X = rng.normal(size=(40, len(FEATURE_NAMES)))
        y = X[:, 0] * 10 + rng.normal(size=40)
        model = lightgbm.LGBMRegressor(
            n_estimators=5, min_child_samples=1, random_state=7,
            deterministic=True, n_jobs=1, verbose=-1).fit(X, y)
        cls.booster_str = model.booster_.model_to_string()
        cls.artifact = {
            "schema": "dt-options-value-model-v1",
            "kind": "lightgbm_booster", "target": "decision_value_usd",
            "features": list(FEATURE_NAMES), "booster": cls.booster_str,
            "threshold": 0.0, "threshold_frozen_on": "validation",
            "selection_rule": "test", "dataset_sha256": "0" * 64,
            "train_end": "2024-12-31", "validation_end": "2025-12-31",
            "seed": 7, "validation_net_usd": 0.0,
            "holdout_reference": {"n_selected": 0, "net_usd": 0.0}}
        _canonical, cls.sha = canonical_sha256(cls.artifact)

    def _write(self, directory, artifact):
        canonical, sha = canonical_sha256(artifact)
        path = Path(directory) / "artifact.json"
        path.write_text(canonical, encoding="utf-8", newline="\n")
        return path, sha

    def test_load_artifact_verifies_hash_schema_and_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, sha = self._write(tmp, self.artifact)
            bundle = load_artifact(path, expected_sha256=sha)
            self.assertEqual(bundle["sha256"], self.sha)
            for tamper in ({"threshold": 1.0},
                           {"booster": self.booster_str + " "}):
                bad, _ = self._write(tmp, {**self.artifact, **tamper})
                with self.assertRaises(ValueError):
                    load_artifact(bad, expected_sha256=sha)
            for broken in ({"schema": "wrong"},
                           {"features": ["r1_bps"]},
                           {"threshold": math.inf}):
                bad = {**self.artifact, **broken}
                path2, sha2 = self._write(tmp, bad)
                with self.assertRaises(ValueError):
                    load_artifact(path2, expected_sha256=sha2)

    def test_reference_contract_matches_tournament_rule(self):
        rows = [_row("SPY261211C00700000"), _row("SPY261211C00705000"),
                _row("SPY261209C00720000"), _row("SPY261211P00700000")]
        picked = option_tournament.reference_rows(rows)
        self.assertEqual(len(picked), 1)
        symbols = [r["symbol"] for r in rows]
        self.assertEqual(
            reference_contract(symbols, "call", DAY, SPOT),
            picked[0]["symbol"])
        # nearer expiry dominates strike distance, puts are filtered
        self.assertEqual(picked[0]["symbol"], "SPY261209C00720000")
        self.assertIsNone(
            reference_contract(["SPY261211P00700000"], "call", DAY, SPOT))

    def test_decide_threshold_boundary_and_payload(self):
        from option_execution_sim import _ts
        from option_ml_dataset import contract_features
        symbol = "SPY261211C00700000"
        plan, spy = _plan(), _spy_bars()
        option_bars = [{"t": _ts("2026-12-08T14:40:00Z"), "c": 5.0},
                       {"t": _ts("2026-12-08T14:50:00Z"), "c": 5.5}]
        feats = [round(v, 6) for v in
                 contract_features(symbol, plan, spy, option_bars)]
        booster = lightgbm.Booster(model_str=self.booster_str)
        score = float(booster.predict(np.asarray([feats]))[0])
        at = {"artifact": {**self.artifact, "threshold": score},
              "booster": booster, "sha256": self.sha}
        above = {"artifact": {**self.artifact, "threshold": score + 1e-6},
                 "booster": booster, "sha256": self.sha}
        traded = decide(at, plan, symbol, spy, option_bars)
        self.assertEqual(traded["action"], "trade")
        self.assertEqual(traded["score_usd"], round(score, 6))
        self.assertEqual(len(traded["features"]), 17)
        self.assertIs(traded["paper_order_authorized"], False)
        self.assertEqual(traded["artifact_sha256"], self.sha)
        self.assertEqual(
            decide(above, plan, symbol, spy, option_bars)["action"],
            "abstain")
        self.assertEqual(
            decide(at, plan, None, [], [])["reason"],
            "no_direction_matched_contract")

    def test_incomplete_spy_bars_is_unresolved_without_fabrication(self):
        booster = lightgbm.Booster(model_str=self.booster_str)
        bundle = {"artifact": self.artifact, "booster": booster,
                  "sha256": self.sha}
        plan = _plan()
        for spy in (_spy_bars(20),                       # too short (end=29)
                    _spy_bars(30)[:10] + [None] + _spy_bars(30)[11:]):
            outcome = decide(bundle, plan, "SPY261211C00700000", spy, [])
            self.assertEqual(outcome["action"], "unresolved")
            self.assertNotIn("score_usd", outcome)
            self.assertNotIn("features", outcome)

    def _protocol(self, directory, sha, **overrides):
        protocol = {"schema": "dt-options-shadow-protocol-v1",
                    "arm": "options_value_v1",
                    "mode": "shadow_decisions_only",
                    "paper_order_authorized": False,
                    "live_order_authorized": False,
                    "artifact_path": "artifact.json",
                    "artifact_sha256": sha,
                    "cohort_start": "2026-12-08", **overrides}
        path = Path(directory) / "protocol.json"
        path.write_text(json.dumps(protocol), encoding="utf-8")
        return path

    def test_protocol_guard_refuses_order_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ({"paper_order_authorized": True},
                        {"live_order_authorized": True},
                        {"mode": "paper"}, {"schema": "wrong"}):
                path = self._protocol(tmp, self.sha, **bad)
                with self.assertRaises(RuntimeError):
                    load_protocol(path)

    def test_runner_is_idempotent_get_only_and_defers_fetch_errors(self):
        urls = []

        def transport(url):
            urls.append(url)
            self.assertTrue(url.startswith("https://data.alpaca.markets"))
            self.assertNotIn("order", url)
            if "/v2/stocks/bars" in url:
                bars = [{"t": f"2026-12-08T14:{30 + i:02d}:00Z",
                         **{k: str(v) for k, v in bar.items()}}
                        for i, bar in enumerate(_spy_bars())]
                return {"bars": {"SPY": bars}, "next_page_token": None}
            if "/v1beta1/options/bars" in url:
                return {"bars": {"SPY261211C00700000": [
                    {"t": "2026-12-08T14:40:00Z", "o": 5, "h": 5, "l": 5,
                     "c": "5.0", "v": 10}]}, "next_page_token": None}
            raise AssertionError(f"unexpected url {url}")

        def broken(url):
            raise TimeoutError("network down")

        plan_json = json.dumps({
            "signal_at": "2026-12-08T15:00:00Z",
            "spot_at_selection": SPOT,
            "signal": {"direction": "call"},
            "contracts": [{"symbol": "SPY261211C00700000"},
                          {"symbol": "SPY261211P00700000"}]})
        early = json.dumps(json.loads(plan_json))
        with tempfile.TemporaryDirectory() as tmp:
            _path, sha = self._write(tmp, self.artifact)
            protocol = self._protocol(tmp, sha)
            db = Path(tmp) / "evidence.sqlite"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE option_capture_plans ("
                         "candidate_id TEXT PRIMARY KEY, signal_at TEXT, "
                         "deadline TEXT, plan_json TEXT, created_at TEXT, "
                         "finished_at TEXT)")
            conn.executemany(
                "INSERT INTO option_capture_plans VALUES (?,?,?,?,?,?)",
                [(f"SPY:{DAY}:orb", "2026-12-08T15:00:00Z", "x",
                  plan_json, "x", None),
                 ("SPY:2026-12-05:orb", "2026-12-05T15:00:00Z", "x",
                  early, "x", None)])
            conn.commit()
            conn.close()
            quiet = lambda *a, **k: None
            deferred = run(db, protocol_path=protocol, key="k", secret="s",
                           transport=broken, log=quiet)
            self.assertEqual(deferred["deferred_fetch_error"], 1)
            self.assertEqual(deferred["decided"], 0)
            self.assertEqual(deferred["skipped_pre_cohort"], 1)
            first = run(db, protocol_path=protocol, key="k", secret="s",
                        transport=transport, log=quiet)
            self.assertEqual(first["decided"], 1)
            fetches = len(urls)
            second = run(db, protocol_path=protocol, key="k", secret="s",
                         transport=transport, log=quiet)
            self.assertEqual(second["decided"], 0)
            self.assertEqual(second["already_recorded"], 1)
            self.assertEqual(len(urls), fetches)  # no refetch when recorded
            conn = sqlite3.connect(db)
            rows = conn.execute(
                "SELECT event_id, candidate_id, payload_json FROM evidence "
                "WHERE kind='shadow_value_decision'").fetchall()
            conn.close()
            self.assertEqual(len(rows), 1)
            event_id, candidate_id, payload = rows[0]
            self.assertEqual(event_id, f"shadow_value:SPY:{DAY}:orb:"
                                       f"{sha[:12]}")
            self.assertEqual(candidate_id, f"SPY:{DAY}:orb")
            decision = json.loads(payload)
            self.assertIn(decision["action"], ("trade", "abstain"))
            self.assertIs(decision["paper_order_authorized"], False)
            self.assertEqual(decision["symbol"], "SPY261211C00700000")
            self.assertEqual(len(decision["features"]), 17)


if __name__ == "__main__":
    unittest.main()
