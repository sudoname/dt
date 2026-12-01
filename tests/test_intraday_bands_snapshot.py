"""Check that the checked-in research outputs reproduce from the frozen SPY file."""
import json
import tempfile
import unittest
from pathlib import Path

from intraday_bands import ROOT, run, write_ledger


class BandOutputTests(unittest.TestCase):
    def test_frozen_data_reproduces_report_and_trade_ledger(self):
        report, trades = run(ROOT / "data/spy_1min.csv")
        output = ROOT / "results/research"
        expected = json.loads((output / "intraday_bands.json").read_text(encoding="utf-8"))
        self.assertEqual(report, expected)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trades.csv"
            write_ledger(path, trades)
            self.assertEqual(path.read_text(encoding="utf-8"),
                             (output / "intraday_bands_trades.csv").read_text(encoding="utf-8"))
