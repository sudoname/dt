import csv
from io import StringIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase, mock
from urllib.parse import parse_qs, urlsplit

from fetch_premarket import fetch_bars
from fetch_sip_basket import acquire, write_month


def bar(t):
    return {"t": t, "o": 100, "h": 101, "l": 99, "c": 100.5, "v": 100}


class FetchBasketTests(TestCase):
    def test_requested_symbol_sip_raw_and_pagination(self):
        calls = []
        def get(url):
            parts = urlsplit(url)
            self.assertEqual(parts.hostname, "data.alpaca.markets")
            q = parse_qs(parts.query)
            calls.append(q)
            return {"bars": {"AMD": [len(calls)]}, "next_page_token": "p2" if len(calls) == 1 else None}
        result = fetch_bars("test", "test", symbol="AMD", feed="sip", asof="-",
                            start="2024-03-11", end="2024-03-12", transport=get, pause=0)
        self.assertEqual(result, [1, 2])
        for q in calls:
            self.assertEqual([q[k][0] for k in ("symbols", "feed", "asof", "adjustment", "timeframe")],
                             ["AMD", "sip", "-", "raw", "1Min"])
        self.assertEqual(calls[1]["page_token"], ["p2"])

    def test_grid_filters_extended_hours_and_preserves_missing_minutes(self):
        grid = ["20241129143000", "20241129143100", "20241129175900", "20241202143000"]
        buf = StringIO()
        coverage = write_month(csv.writer(buf),
            [bar("2024-11-29T14:30:00Z"), bar("2024-11-29T17:59:00Z"),
             bar("2024-11-29T18:00:00Z"), bar("2024-12-02T14:30:00Z")], grid)
        self.assertEqual(coverage["missing_minutes"], 1)
        self.assertEqual([r[2] for r in csv.reader(StringIO(buf.getvalue()))], ["1", "210", "1"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            write_month(csv.writer(StringIO()), [bar("2024-11-29T14:30:00Z")] * 2, grid)

    def test_partial_acquisition_never_appears_as_published_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "grid.csv"
            ref.write_text("iminu\n20240311133000\n")
            out = Path(tmp) / "basket"
            with mock.patch("fetch_sip_basket.download_month",
                            side_effect=[[bar("2024-03-11T13:30:00Z")], []]):
                with self.assertRaisesRegex(ValueError, "no regular-session bars"):
                    acquire(out, ref, ["SPY", "BP"], "test", "test")
            self.assertFalse(out.exists())
            with mock.patch("fetch_sip_basket.download_month",
                            return_value=[bar("2024-03-11T13:30:00Z")]):
                result = acquire(out, ref, ["SPY", "BP"], "test", "test")
            self.assertEqual(result["symbols"].keys(), {"SPY", "BP"})
            self.assertEqual(result, json.loads((out / "manifest.json").read_text()))
            self.assertEqual(json.loads((out / "coverage.json").read_text())["BP"]["202403"]["observed_minutes"], 1)
