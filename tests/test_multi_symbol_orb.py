from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from multi_symbol_orb import LEVELS, effective_trades, markdown, pooled, requested_symbol_results, spy_gate
from universe_data import PROTOCOL, build_manifest, daily_metrics, inventory, membership

RULE = json.loads(PROTOCOL.read_text())
HEADER = "iminu,idte,itick,pcls,phgh,plow,popn,pvol\n"


def sample_csv(day, minutes):
    start = datetime.fromisoformat(day + "T14:30:00").replace(tzinfo=timezone.utc)
    return "".join((start + timedelta(minutes=i)).strftime("%Y%m%d%H%M%S") +
                   ",20240102,1,100,101,99,100,1000\n" for i in minutes)


class UniverseTests(unittest.TestCase):
    def test_published_basket_matches_manifest_summary_and_sleeve_trades(self):
        path = Path("results/research/multi_symbol_orb.json")
        report = json.loads(path.read_text())
        manifest = report["input_manifest"]
        manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(manifest_bytes).hexdigest(), report["manifest_sha256_canonical_json"])
        self.assertEqual(set(manifest["symbols"]), set(report["per_symbol"]))
        self.assertEqual(markdown(report), path.with_suffix(".md").read_text(encoding="utf-8"))
        holdout = report["pooled"]["holdout"]
        books = list(report["per_symbol"].values())
        start = report["protocol"]["holdout_start"]
        trades = [t for book in books for t in book["trades"] if t["date"] >= start]
        self.assertEqual(len(trades), holdout["trades"])
        for level, scenario in holdout["by_assumed_bps"].items():
            self.assertEqual(round(sum(t["pnl"][level] for t in trades), 2), scenario["net_usd"])

    def test_basket_distinguishes_missing_ineligible_and_zero_trades(self):
        def sleeve(sessions):
            return {"chronological": {"holdout": {"sessions": sessions, "trades": 0,
                    "assumed_costs": {"5": {"net_usd": 0.0}}}}}

        rows = requested_symbol_results(["AAPL", "QQQ", "BP"],
                                        {"SPY": sleeve(3), "AAPL": sleeve(0), "QQQ": sleeve(2)})
        self.assertEqual(list(rows), ["AAPL", "QQQ", "BP"])
        self.assertIsNone(rows["BP"]["holdout"])
        self.assertIsNone(rows["AAPL"]["holdout"]["net_usd_5bps"])
        self.assertEqual(rows["QQQ"]["holdout"]["net_usd_5bps"], 0.0)

    def test_entire_published_spy_report_is_reproduced(self):
        gate = spy_gate()
        self.assertEqual((gate["sessions"], gate["holdout_trades"]), (498, 28))

    def test_seasoning_volume_spike_and_append_invariance(self):
        dates = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(95)]
        metrics = {d: (1e9 if i >= 60 else 10, 25) for i, d in enumerate(dates)}
        def run(ds, data):
            return membership(ds, {"A": data}, {"A": dates[0]}, RULE)[0]
        result = run(dates, metrics)
        self.assertFalse(any(result[d] for d in dates[:90]))
        self.assertEqual(result[dates[90]], ["A"])
        self.assertEqual(run(dates[:70], {d: metrics[d] for d in dates[:70]}),
                         {d: result[d] for d in dates[:70]})
        metrics[dates[60]] = (0, 0)
        self.assertEqual(run(dates, metrics)[dates[60]], result[dates[60]])
        all_high = run(dates, {d:(1e9, 25) for d in dates})
        self.assertFalse(any(all_high[d] for d in dates[:60]))
        self.assertEqual(all_high[dates[60]], ["A"])

    def test_missing_date_known_only_after_membership_and_55_day_threshold(self):
        dates = [f"d{i:03}" for i in range(63)]
        a = {d: (1e8, 50) for d in dates[5:60]}
        b = {d: (1e8, 50) for d in dates[6:]}
        members, active = membership(dates, {"A": a, "B": b}, {"A": dates[0], "B": dates[0]}, RULE)
        self.assertEqual(members[dates[60]], ["A"])
        self.assertNotIn(dates[60], active["A"])
        self.assertNotIn(dates[60], active["B"])

    def test_calendar_drops_incomplete_and_duplicate_minutes_without_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "A_1min.csv"
            path.write_text(HEADER + sample_csv("2024-01-02", range(390)) +
                sample_csv("2024-01-03", range(389)) +
                sample_csv("2024-01-04", [*range(390), 389]))
            self.assertEqual(set(daily_metrics(path)), {"2024-01-02"})

    def test_manifest_hashes_parsed_values_and_rejects_mixed_adjustments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "SPY_1min.csv"
            body = HEADER + sample_csv("2024-01-02", range(2))
            path.write_bytes(body.encode())
            a = inventory(path, "test", "split-adjusted")
            path.write_bytes(body.replace(",100,", ",100.00,").replace("\n","\r\n").encode())
            self.assertEqual(a, inventory(path, "test", "split-adjusted"))
            other = path.with_name("A_1min.csv")
            other.write_bytes(path.read_bytes().replace(b",1000",b",2000"))
            self.assertNotEqual(a["parsed_sha256"], inventory(other, "test", "raw")["parsed_sha256"])
            with self.assertRaisesRegex(ValueError, "uniform"):
                build_manifest(path.parent, {"A":{"source":"test", "adjustment":"raw"},
                                     "SPY":{"source":"test", "adjustment":"split-adjusted"}})

    def test_same_date_trades_cluster_and_abstention_is_zero(self):
        dates = [f"d{i}" for i in range(21)]
        trades = [{"date": d, "pnl": {str(b): float(i) for b in LEVELS}}
                  for i,d in enumerate(dates[:-1])]
        subset = {s: trades for s in "AB"}
        r = pooled({s: set(dates) for s in "AB"}, subset, RULE)
        self.assertEqual((r["symbol_sessions"], r["trades"], r["distinct_trade_dates"]), (42, 40, 20))
        self.assertAlmostEqual(r["by_assumed_bps"]["5"]["mean_usd_per_symbol_session"], 380/42)
        self.assertLess(effective_trades(trades * 2), 21)
        iid = r["by_assumed_bps"]["5"]["symbol_day_iid_95ci"]
        clustered = r["headline_date_clustered_95ci_usd_5bps"]
        self.assertGreater(clustered[1] - clustered[0], iid[1] - iid[0])
