"""One-time transport of the reproducible historical study output for review."""
import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path

from intraday_bands import ROOT, run, write_ledger


class OfflineStudyRun(unittest.TestCase):
    def test_frozen_dataset_run(self):
        result, trades = run(ROOT / "data/spy_1min.csv")
        self.assertTrue(result["cohorts"]["holdout"]["sessions"])
        print("DTBANDSJSON " + json.dumps(result, separators=(",", ":")))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trades.csv"
            write_ledger(path, trades)
            coded = base64.b64encode(gzip.compress(path.read_bytes(), mtime=0)).decode()
            for i in range(0, len(coded), 800):
                print("DTBANDSLEDGER " + coded[i:i+800])
        print("DTBANDSEND")
