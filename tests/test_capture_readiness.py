import unittest
from pathlib import Path

from capture_readiness import readiness
from forward_capture import Ledger
import tests.test_option_capture as fixture
from tests.test_paper_service import NOW


class ReadinessTests(unittest.TestCase):
    setUp = fixture.CaptureTests.setUp
    tearDown = fixture.CaptureTests.tearDown

    def test_requires_both_heartbeats_and_matching_breakout_plan(self):
        paper_path = Path(self.tmp.name) / "paper.sqlite"
        paper = Ledger(paper_path)
        try:
            paper.append("entry", "candidate", {}, candidate_id="SPY:2026-11-23:orb",
                         observed_at=NOW.isoformat())
            for ledger, prefix in ((paper, "paper"), (self.ledger, "capture")):
                ledger.db.execute("INSERT INTO meta VALUES (?,?)",
                                  (prefix + "_heartbeat", NOW.isoformat()))
                ledger.db.execute("INSERT INTO meta VALUES (?,?)",
                                  (prefix + "_health", "snapshot_recorded"))
                ledger.db.commit()
            missing = readiness(paper_path, self.path, now=NOW,
                                start_date="2026-11-23")
            self.assertFalse(missing["ready"])
            self.assertEqual(missing["paper_candidates_missing_capture"],
                             ["SPY:2026-11-23:orb"])
            self.capture.step()
            present = readiness(paper_path, self.path, now=NOW,
                                start_date="2026-11-23")
            self.assertTrue(present["ready"])
            self.assertEqual(present["capture_plans"], 1)
        finally:
            paper.close()


if __name__ == "__main__":
    unittest.main()
