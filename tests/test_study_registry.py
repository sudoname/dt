import json
import unittest

from studies.registry import ROOT, render


class StudyRegistryTests(unittest.TestCase):
    def test_register_matches_index_and_each_study_has_evidence(self):
        rows = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))["studies"]
        self.assertEqual(len(rows), len({r["id"] for r in rows}))
        self.assertTrue({"gap-v1", "gap-v2", "gap-v3", "spy-orb", "nn-sweep",
                         "profitability-tournament", "short-premium", "exit-vol"}
                        <= {r["id"] for r in rows})
        for row in rows:
            self.assertTrue(all(row.values()))
            self.assertTrue((ROOT.parent / row["source"].split(":")[-1]).is_file())
        self.assertEqual(render(rows), (ROOT / "REGISTRY.md").read_text(encoding="utf-8"))
