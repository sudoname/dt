import json
import tempfile
import unittest
from pathlib import Path
from profitability_evidence_audit import audit

class EvidenceAuditTests(unittest.TestCase):
    def test_missing_evidence_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            result = audit(d)
            self.assertIsNone(result["public_exact_entry_fills"])
            self.assertFalse(result["tournament_report_present"])
            self.assertFalse(result["dashboard_registry_current"])

    def test_registry_mismatch_and_zero_distinction(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "studies").mkdir()
            (root / "results").mkdir()
            (root / "studies/index.json").write_text(json.dumps({"studies": [{}, {}]}))
            (root / "results/dashboard_data.json").write_text(json.dumps({"historical": {"study_registry": {"count": 1}}, "forward": {"exact_entry_fills": 0}}))
            result = audit(root)
            self.assertFalse(result["dashboard_registry_current"])
            self.assertEqual(result["public_exact_entry_fills"], 0)
