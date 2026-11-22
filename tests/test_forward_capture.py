import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from forward_capture import (Ledger, collect_bars, collect_news,
                             collect_paper_activities, record_alert_conditions,
                             load_paper_env)


NOW = datetime(2026, 11, 23, 15, 35, tzinfo=timezone.utc)


class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(os.path.join(self.tmp.name, "evidence.sqlite"))

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def test_timestamps_and_dedupe(self):
        with self.assertRaises(ValueError):
            self.ledger.append("news", "headline", {}, source_at="2026-11-23T16:00:00Z",
                               observed_at=NOW.isoformat())
        self.assertTrue(self.ledger.append("news", "headline", {"url": "x"},
                                           event_id="x", observed_at=NOW.isoformat()))
        self.assertFalse(self.ledger.append("news", "headline", {"url": "x"},
                                            event_id="x", observed_at=NOW.isoformat()))
        self.assertEqual(len(list(self.ledger.rows(component="news"))), 1)

    def test_env_file_only_loads_paper_keys(self):
        path = os.path.join(self.tmp.name, ".env")
        with open(path, "w") as fh:
            fh.write("ALPACA_API_KEY=paper_key\nALPACA_SECRET_KEY=paper_secret\nPAPER_ORDERS_ENABLED=1\nLIVE_TOKEN=ignore\n")
        with patch.dict(os.environ, {}, clear=True):
            load_paper_env(path)
            self.assertEqual(os.getenv("ALPACA_API_KEY"), "paper_key")
            self.assertEqual(os.getenv("ALPACA_SECRET_KEY"), "paper_secret")
            self.assertEqual(os.getenv("PAPER_ORDERS_ENABLED"), "1")
            self.assertIsNone(os.getenv("LIVE_TOKEN"))

    def test_public_capture_is_first_seen_and_completed_only(self):
        t0 = int(datetime(2026, 11, 23, 15, 33, tzinfo=timezone.utc).timestamp())
        chart = {"chart": {"result": [{"timestamp": [t0, t0 + 60, t0 + 120],
                 "indicators": {"quote": [{"open": [100, 101, 102],
                   "high": [101, 102, 103], "low": [99, 100, 101],
                   "close": [100, 101, 102], "volume": [1, 2, 3]}]}}]}}
        self.assertEqual(collect_bars(self.ledger, ["SPY"], now=NOW,
                                      fetch=lambda _: chart), 2)
        self.assertEqual(collect_bars(self.ledger, ["SPY"], now=NOW,
                                      fetch=lambda _: chart), 0)
        rss = "<rss><channel><item><title>News</title><link>https://example.org/n</link><pubDate>Mon, 23 Nov 2026 15:30:00 GMT</pubDate></item></channel></rss>"
        self.assertEqual(collect_news(self.ledger, ["SPY"], now=NOW,
                                      fetch=lambda _: rss), 1)
        self.assertEqual(collect_news(self.ledger, ["SPY"], now=NOW,
                                      fetch=lambda _: rss), 0)
        row = list(self.ledger.rows(component="news"))[0]
        self.assertEqual(row["observed_at"], NOW.isoformat())
        self.assertEqual(row["source_at"], "2026-11-23T15:30:00+00:00")

    def test_paper_activity_get_only(self):
        urls = []
        def fetch(url, headers):
            urls.append(url)
            if url.endswith("/v2/account"):
                return {"id": "paper-account-one", "status": "ACTIVE"}
            return [{"id": "a1", "activity_type": "FILL", "order_id": "o1",
                     "transaction_time": "2026-11-23T15:34:00Z"}]
        with patch.dict(os.environ, {"ALPACA_API_KEY": "key", "ALPACA_SECRET_KEY": "secret"}):
            self.assertEqual(collect_paper_activities(self.ledger, now=NOW, fetch=fetch), 1)
            self.assertEqual(collect_paper_activities(self.ledger, now=NOW, fetch=fetch), 0)
        self.assertEqual(len(urls), 4)
        self.assertTrue(all("paper-api.alpaca.markets/v2/account" in u for u in urls))
        self.assertTrue(all("key" not in u and "secret" not in u for u in urls))
        with self.assertRaisesRegex(ValueError, "account ID changed"):
            self.ledger.lock_paper_account("some-other-account")

    def test_alert_is_observation_after_plan_not_delivery_or_fill(self):
        cid = "SPY:2026-11-23"
        self.ledger.append("exit", "plan", {"symbol": "SPY", "stop": 99, "target": 102},
                           candidate_id=cid, observed_at="2026-11-23T15:33:30Z")
        self.ledger.append("scanner", "market_bar",
                           {"symbol": "SPY", "bar_start_utc": "2026-11-23T15:33:00Z",
                            "low": 98, "high": 103}, candidate_id=cid,
                           observed_at="2026-11-23T15:34:00Z")
        self.assertEqual(record_alert_conditions(self.ledger, now=NOW), 0)
        self.ledger.append("scanner", "market_bar",
                           {"symbol": "SPY", "bar_start_utc": "2026-11-23T15:34:00Z",
                            "low": 98, "high": 103}, candidate_id=cid,
                           observed_at="2026-11-23T15:35:00Z")
        self.assertEqual(record_alert_conditions(self.ledger, now=NOW), 1)
        self.assertEqual(record_alert_conditions(self.ledger, now=NOW), 0)
        payload = list(self.ledger.rows(component="alerts"))[0]["payload"]
        self.assertEqual((payload["condition"], payload["delivery"], payload["broker_fill"]),
                         ("stop_touched", "not_sent", "unknown"))


if __name__ == "__main__":
    unittest.main()
