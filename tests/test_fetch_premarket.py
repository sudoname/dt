import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path

from fetch_premarket import (FeedUnavailable, fetch_bars, premarket_rows,
                             write_csv)


def params_of(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class FetchBarsTests(unittest.TestCase):
    def test_pagination_concatenates_and_sends_expected_params(self):
        urls = []
        pages = [{"bars": {"SPY": [{"t": "a"}]}, "next_page_token": "tok"},
                 {"bars": {"SPY": [{"t": "b"}]}, "next_page_token": None}]

        def transport(url):
            urls.append(url)
            return pages[len(urls) - 1]

        bars = fetch_bars("k", "s", start="2024-03-11T00:00:00Z",
                          end="2026-03-14T00:00:00Z", feed="sip",
                          transport=transport, pause=0)
        self.assertEqual([bar["t"] for bar in bars], ["a", "b"])
        first = params_of(urls[0])
        self.assertEqual(first["symbols"], "SPY")
        self.assertEqual(first["timeframe"], "1Min")
        self.assertEqual(first["feed"], "sip")
        self.assertEqual(first["limit"], "10000")
        self.assertEqual(first["adjustment"], "raw")
        self.assertNotIn("page_token", first)
        self.assertEqual(params_of(urls[1])["page_token"], "tok")

    def test_http_403_raises_typed_feed_error(self):
        def transport(url):
            raise urllib.error.HTTPError(url, 403, "forbidden", {}, None)

        with self.assertRaises(FeedUnavailable):
            fetch_bars("k", "s", start="s", end="e", feed="sip",
                       transport=transport, pause=0)

    def test_missing_credentials_rejected(self):
        with self.assertRaises(ValueError):
            fetch_bars("", "s", start="s", end="e", feed="sip")

    def test_runaway_pagination_hits_the_cap(self):
        def transport(url):
            return {"bars": {"SPY": []}, "next_page_token": "again"}

        with self.assertRaises(RuntimeError):
            fetch_bars("k", "s", start="s", end="e", feed="sip",
                       transport=transport, pause=0)


class PremarketRowTests(unittest.TestCase):
    def test_et_window_boundaries_winter(self):
        # Winter: ET = UTC-5. 04:00 ET == 09:00Z, 09:29 ET == 14:29Z.
        def bar(t):
            return {"t": t, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 10}

        rows = premarket_rows([bar("2026-01-05T08:59:00Z"),   # 03:59 ET drop
                               bar("2026-01-05T09:00:00Z"),   # 04:00 ET keep
                               bar("2026-01-05T14:29:00Z"),   # 09:29 ET keep
                               bar("2026-01-05T14:30:00Z")])  # 09:30 ET drop
        self.assertEqual([row["iminu"] for row in rows],
                         ["20260105090000", "20260105142900"])
        self.assertEqual(rows[0]["pcls"], 1.5)
        self.assertEqual(rows[0]["phgh"], 2.0)

    def test_summer_offset_is_respected(self):
        # Summer: ET = UTC-4. 09:29 ET == 13:29Z kept, 13:30Z dropped.
        def bar(t):
            return {"t": t, "o": 1, "h": 1, "l": 1, "c": 1, "v": 1}

        rows = premarket_rows([bar("2025-06-02T13:29:00Z"),
                               bar("2025-06-02T13:30:00Z")])
        self.assertEqual([row["iminu"] for row in rows], ["20250602132900"])


class WriteCsvTests(unittest.TestCase):
    def test_sorted_with_header_and_atomic(self):
        rows = [{"iminu": "20260105090100", "popn": 2, "phgh": 2, "plow": 2,
                 "pcls": 2, "pvol": 2},
                {"iminu": "20260105090000", "popn": 1, "phgh": 1, "plow": 1,
                 "pcls": 1, "pvol": 1}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / "pm.csv"
            write_csv(rows, path)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertFalse(path.with_suffix(".tmp").exists())
        self.assertEqual(lines[0], "iminu,popn,phgh,plow,pcls,pvol")
        self.assertTrue(lines[1].startswith("20260105090000,"))
        self.assertTrue(lines[2].startswith("20260105090100,"))


if __name__ == "__main__":
    unittest.main()
