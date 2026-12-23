import hashlib
import json
import unittest
from pathlib import Path

import patternexit_945_orb as p


class PatternExit(unittest.TestCase):
    def setUp(self):
        self.b = [(100, 101, 99, 100)] * 390

    def test_range_edges_first_only(self):
        self.b[14] = (100, 103, 97, 100)
        self.assertEqual(p.opening(self.b), (103, 97))
        self.b[19] = (100, 103, 97, 103)
        self.b[24] = (100, 103, 97, 97)
        self.b[29] = (100, 105, 99, 104)
        self.b[34] = (100, 100, 96, 96)
        self.assertEqual(p.signal(self.b), (30, 1))
        self.b[29] = self.b[0]
        self.assertEqual(p.signal(self.b), (35, -1))

    def test_last_signal(self):
        self.b[384] = (100, 102, 100, 102)
        self.assertIsNone(p.signal(self.b))
        self.b[379] = self.b[384]
        self.assertEqual(p.signal(self.b), (380, 1))

    def test_gaps_sizing(self):
        for side, op in [(1, 99), (1, 98), (-1, 101), (-1, 102)]:
            self.b[20] = (op, op, op, op)
            self.assertIsNone(p.trade(self.b, 20, side))
        for op, q, flag in [
            (102, 16, False),
            (149, 1, False),
            (150, 1, True),
            (99.1, 500, False),
        ]:
            self.b[20] = (op, op, op, op)
            t = p.trade(self.b, 20, 1)
            self.assertEqual((t["shares"], t["over_risk"]), (q, flag))

    def test_exit_paths_both_directions(self):
        for bar, price, reason in [
            ((100, 102, 100, 101), 102, "target"),
            ((100, 101, 99, 100), 99, "stop"),
            ((100, 102, 98, 101), 99, "stop"),
            ((97, 98, 96, 97), 97, "stop"),
            ((103, 104, 102, 103), 102, "target"),
        ]:
            for side in (1, -1):
                op, h, low, c = bar
                self.b[21] = (
                    bar if side == 1 else (200 - op, 200 - low, 200 - h, 200 - c)
                )
                self.assertEqual(
                    p.resolve(self.b, 21, side, 100 - side, 100 + 2 * side),
                    (21, 100 + side * (price - 100), reason),
                )

    def test_close_and_causality(self):
        self.b[19] = (100, 120, 80, 102)
        self.b[20] = (103, 110, 102, 105)
        self.b[21] = (105, 111, 100, 110)
        self.assertEqual(p.trade(self.b, 20, 1, same_close=True)["j"], 20)
        early = p.trade(self.b, *p.signal(self.b))
        self.assertEqual((early["entry"], early["j"]), (103, 21))
        self.b[22:] = [(99, 100, 98, 98)] * 758
        self.assertEqual(early, p.trade(self.b, *p.signal(self.b)))

    def test_flat(self):
        self.b[385] = (103, 120, 80, 100)
        self.assertEqual(p.resolve(self.b, 20, 1, 98, 105), (385, 103, "flat"))

    def test_verdict(self):
        self.assertTrue(p.verdict(29, 1, 1).startswith("underpowered"))
        self.assertTrue(p.verdict(30, 1, 1).startswith("supported"))
        for net, lo in [(1, 0), (0, 1), (-1, -1)]:
            self.assertTrue(p.verdict(30, net, lo).startswith("not supported"))

    def test_registration(self):
        rows = json.loads(Path("studies/index.json").read_text(encoding="utf8"))[
            "studies"
        ]
        reg = next(x["registration"] for x in rows if x["id"] == "patternexit-945-orb")
        self.assertEqual(
            hashlib.sha256(reg["frozen_rules"].encode()).hexdigest(),
            reg["frozen_rules_sha256"],
        )
        spec = Path("studies/PATTERNEXIT_945_ORB_SPEC.md").read_text(encoding="utf8")
        self.assertEqual(
            hashlib.sha256(spec.encode()).hexdigest(), reg["protocol_sha256"]
        )

    def test_matching(self):
        days = {"a": self.b, "b": self.b}
        t = p.trade(self.b, 20, -1)
        paths = p.random_paths(days, {"a": t})
        self.assertTrue((paths["b"] == 0).all())
        self.assertTrue((paths["a"][:, 1] == t["pnl"]["5"]).all())

    def test_result_reconciliation(self):
        result = json.loads(p.OUTPUT.with_suffix(".json").read_text(encoding="utf8"))
        frozen = json.loads(Path("results/spy_orb.json").read_text())
        for name, cohort in result["cohorts"].items():
            arms = cohort["arms"]
            for b in map(str, p.COSTS):
                self.assertAlmostEqual(
                    arms["headline"]["costs"][b]["net"],
                    sum(arms[k]["costs"][b]["net"] for k in ("long", "short")),
                )
                if name in frozen["summaries"]:
                    archived = frozen["summaries"][name]["by_cost_bps_per_side"][b]
                    self.assertEqual(
                        round(arms["frozen"]["costs"][b]["net"], 2), archived["net_pnl"]
                    )
            self.assertEqual(len(cohort["random"]["equity"]), len(cohort["dates"]))
            for arm in arms.values():
                self.assertAlmostEqual(
                    arm["equity"][-1] - 5000, arm["costs"]["5"]["net"]
                )
