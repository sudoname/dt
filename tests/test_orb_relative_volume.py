from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from orb_relative_volume import group_stats, markdown, score, volume_ratio
from orb_sip_quotes import boundary, collect_trade, fetch, fingerprints, pick, projection, sizes, PROTOCOL


def quote(timestamp, bid=100, ask=100.02, depth=100):
    return dict(t=timestamp, bp=bid, ap=ask, bs=depth, **{"as": depth, "c": ["R"]})


class RelativeVolumeTests(unittest.TestCase):
    def test_volume_prefix_history_ties_and_abstentions(self):
        history = [[10, 20, 99]] * 20
        self.assertEqual(volume_ratio([1, 20, 2e7], history, 1, 20), 1)
        self.assertEqual(volume_ratio([1, 21, 21], history, 1, 20), 1.05)
        self.assertEqual(volume_ratio([1, 21, 8e8], history, 1, 20), 1.05)
        self.assertIsNone(volume_ratio([2], [], 0, 20))
        self.assertIsNone(volume_ratio([2], [[0]] * 20, 0, 20))
        rule = json.loads(PROTOCOL.read_text())
        self.assertFalse(1 > rule["threshold_exclusive"])

    def test_asof_never_uses_future_or_superseded_regular_quote(self):
        at = boundary("2026-03-10","09:50")
        self.assertEqual(at, datetime(2026,3,10,13,50,tzinfo=timezone.utc))
        past = quote("2026-03-10T13:49:59.100000001Z")
        after = quote("2026-03-10T13:50:00.000000001Z")
        self.assertEqual(pick([past,after], at, 1), past)
        self.assertIsNone(pick([after], at, 1))
        self.assertIsNone(pick([quote("2026-03-10T13:49:58.999999999Z")], at, 1))
        self.assertIsNone(pick([past,dict(past,t="2026-03-10T13:49:59.9Z",c=["F"]),after],at,1))

    def test_first_exit_trigger_and_no_future_minute(self):
        at = boundary("2026-03-10","09:50")
        stop = dict(outcome="stop",stop=99,target=101)
        qs = [quote("2026-03-10T13:49:59.4Z"),quote("2026-03-10T13:50:05Z",98.8),
              quote("2026-03-10T13:50:22Z",98.1)]
        self.assertEqual(pick(qs,at,1,stop),qs[1])
        self.assertIsNone(pick([quote("2026-03-10T13:51:00Z",98)],at,1,stop))
        target = dict(stop,outcome="target")
        self.assertIsNone(pick(qs,at,1,target))
        gap = quote("2026-03-10T13:49:59.5Z",98)
        self.assertEqual(pick([gap,*qs[1:]],at,1,stop),gap)

    def test_depth_misses_and_unknown_exits(self):
        t = dict(date="2026-03-10",entry_at_et="09:50",exit_at_et="09:50",shares=101,
                 outcome="target",target=101,stop=99)
        entry=quote("2026-03-10T13:50:00Z",depth=101)
        end=quote("2026-03-10T13:50:18Z",101,101.01,101)
        self.assertEqual(sizes(dict(entry,bs=2),"2025-10-31")[0],200)
        self.assertEqual(sizes(dict(entry,bs=2),"2025-11-03")[0],2)
        self.assertEqual(projection({"entry":dict(entry,**{"as":100}),"exit":None},t,1,1),
                         ("missed_entry_depth",0))
        self.assertEqual(projection({"entry":entry,"exit":dict(end,bs=100)},t,1,1),
                         ("unresolved_exit_depth",None))
        self.assertEqual(projection({"entry":entry,"exit":None},t,1,1),
                         ("unresolved_exit_quote_or_trigger",None))
        status, net = projection({"entry":entry,"exit":end},t,1,1)
        self.assertEqual(status,"quote_marked")
        self.assertAlmostEqual(net,101*.98-2)

    def test_paired_denominator_keeps_no_trades_and_missing_evidence(self):
        dates = {"a":2, "b":1}
        rule = {"bootstrap_samples":2000,"bootstrap_seed":19}
        r = score(dates,[("a",False,-6),("a",True,3)],rule)
        self.assertEqual(r["baseline"]["mean_usd_per_symbol_day"],-1)
        self.assertEqual(r["filtered"]["mean_usd_per_symbol_day"],1)
        self.assertEqual(r["paired_filtered_minus_baseline"]["mean_usd_per_symbol_day"],2)
        r = score(dates,[("a",False,None),("a",True,0)],rule)
        self.assertIsNone(r["baseline"])
        self.assertIsNone(r["paired_filtered_minus_baseline"])
        self.assertEqual(r["filtered"]["net_usd"],0)

    def test_quote_pagination_sip_and_repeated_token(self):
        stamp = boundary("2025-01-02","09:50")
        def page(url):
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["feed"],["sip"])
            self.assertEqual(params["asof"],["-"])
            return {"quotes":{"SPY":[{"part": 2 if "page_token" in params else 1}]},
                    "next_page_token":None if "page_token" in params else "next"}
        self.assertEqual(fetch("SPY",stamp,stamp,{},page,lambda _:None),[{"part":1},{"part":2}])
        with self.assertRaisesRegex(ValueError,"repeated"):
            fetch("SPY",stamp,stamp,{},lambda _:{"quotes":{},"next_page_token":"x"},lambda _:None)

    def test_same_minute_entry_precedes_exit_and_retained_spread_uses_resolved_pairs(self):
        trade = dict(date="2026-03-10",entry_at_et="09:50",exit_at_et="09:50",
                     shares=5,outcome="stop",stop=99,target=101)
        entry = quote("2026-03-10T13:49:59.3Z",100,100.02)
        exit_quote = quote("2026-03-10T13:50:00.000000001Z",98.9,98.94)
        with patch("orb_sip_quotes.fetch", return_value=[entry,exit_quote]) as fetcher:
            evidence = collect_trade("AAPL", trade, 1, {})
        fetcher.assert_called_once()
        self.assertEqual(evidence, {"entry":entry,"exit":exit_quote})
        status, net = projection(evidence, trade, 1, 1)
        marked = dict(quote_status=status, quote_net=net, spread_usd=.15,
                      gross_bps=1, entry_halfspread_bps=1, exit_halfspread_bps=2)
        group = group_stats([marked,dict(marked,quote_status="missing_entry_quote",
                                         quote_net=None,spread_usd=None,entry_halfspread_bps=None)])
        self.assertEqual(group["marked_round_trips"],1)
        self.assertEqual(group["mean_displayed_round_trip_spread_usd_vs_mid"],.15)
        self.assertEqual(group["mean_modeled_net_usd_per_marked_trip"],-7.6)

    def test_report_reconciles_with_registered_protocol_and_decisions(self):
        path = Path("results/research/orb_relative_volume.json")
        report = json.loads(path.read_text())
        self.assertEqual(markdown(report), path.with_suffix(".md").read_text(encoding="utf-8"))
        for key, digest in fingerprints().items():
            self.assertEqual(report[key], digest)
        self.assertEqual(sum(r["trades"] for r in report["cohorts"].values()),
                         len(report["decisions"]))
        for record in report["decisions"].values():
            ratio = record["rvol"]
            self.assertEqual(record["retained"], ratio is not None and ratio > 1)
