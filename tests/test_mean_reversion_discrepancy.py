import hashlib
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from mean_reversion_discrepancy import PROTOCOL, STUDY_ID, run_study, verify_protocol
from williams_r_study import ROOT, Day

DATES = ['2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08']
BARS = [Day(DATES[0], 99, 100, 90, 99), Day(DATES[1], 99, 100, 90, 90),
        Day(DATES[2], 92, 103, 90, 102), Day(DATES[3], 101, 103, 99, 102)]
KEY = ('2026-02-06', 80)
QUOTE = {'bid': 12, 'ask': 13, 'bid_size': 1, 'ask_size': 1, 'delta': .90}
BOOK = {('SPY', DATES[2], '09:31:00'): {KEY: QUOTE},
        ('SPY', DATES[2], '09:32:00'): {KEY: QUOTE},
        ('SPY', DATES[3], '09:32:00'): {KEY: {**QUOTE, 'bid': 20, 'ask': 21}}}
SPOT = {DATES[2]: 92}
COMPLETE = {('SPY', DATES[2])}


def triple_bars():
    """200 rising closes, four 1.0 drops (entry), three 1.0 gains (exit)."""
    closes = [100.0 + 0.1 * i for i in range(200)]
    closes += [118.9, 117.9, 116.9, 115.9, 116.9, 117.9, 118.9]
    days, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev if i else c
        days.append(Day((date(2025, 1, 1) + timedelta(i)).isoformat(),
                        o, max(o, c) + 0.5, min(o, c) - 0.5, c))
        prev = c
    return days


class RegistryTests(unittest.TestCase):
    def test_protocol_hash_matches_registration(self):
        digest, prior = verify_protocol()
        text = (ROOT / PROTOCOL).read_text(encoding="utf-8")
        self.assertEqual(digest, hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(prior, 22)
        rows = json.loads((ROOT / "studies/index.json").read_text(encoding="utf-8"))
        row = next(r for r in rows["studies"] if r["id"] == STUDY_ID)
        self.assertEqual(row["protocol_sha256"], digest)


class WilliamsPairTests(unittest.TestCase):
    def test_matched_pair_full_evidence(self):
        report = run_study('SPY', BARS, SPOT, BOOK, COMPLETE, strategy='williams')
        o = report['matched_outcomes']
        self.assertEqual((o['opportunities'], o['matched']), (1, 1))
        self.assertTrue(o['complete'])
        self.assertEqual(o['verdict'], 'sign_agreement')
        self.assertEqual(o['sign_flips'], 0)
        self.assertEqual(o['matched_option_net_usd'], 698)
        self.assertAlmostEqual(o['matched_proxy_net_usd'], 481.644048)
        self.assertAlmostEqual(o['matched_net_delta_usd'], 698 - 481.644048)
        (row,) = report['trace']
        self.assertEqual((row['entry'], row['exit']), (DATES[2], DATES[3]))
        self.assertFalse(row['sign_flip'])
        c = report['chain_coverage']
        self.assertEqual((c['required'], c['present'], c['missing']), (3, 3, 0))
        self.assertEqual([s['purpose'] for s in c['snapshots']],
                         ['selection', 'entry', 'exit'])
        self.assertEqual(report['promotion'], 'BLOCK')

    def test_incomplete_chain_blocks_verdict(self):
        report = run_study('SPY', BARS, SPOT, BOOK, set(), strategy='williams')
        o = report['matched_outcomes']
        self.assertEqual(o['matched'], 0)
        self.assertEqual(o['unmatched_reasons'], {'unresolved_chain': 1})
        self.assertIsNone(o['verdict'])
        self.assertIsNone(o['matched_option_net_usd'])
        c = report['chain_coverage']
        self.assertEqual((c['required'], c['present']), (3, 2))
        (missing,) = [s for s in c['snapshots'] if not s['present']]
        self.assertEqual(missing['purpose'], 'selection')

    def test_open_underlying_position_never_matched(self):
        report = run_study('SPY', BARS[:3], SPOT, BOOK, COMPLETE,
                           strategy='williams')
        (row,) = report['trace']
        self.assertIsNone(row['exit'])
        self.assertIsNone(row['proxy_net_usd'])
        self.assertFalse(row['matched'])
        self.assertEqual(row['reason'], 'open_underlying_position')
        self.assertEqual(row['option_status'], 'open')
        c = report['chain_coverage']
        self.assertEqual((c['required'], c['present']), (2, 2))
        self.assertIsNone(report['matched_outcomes']['verdict'])

    def test_ledger_cohort_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'research.db'
            first = run_study('SPY', BARS, SPOT, BOOK, COMPLETE,
                              strategy='williams', db=db)
            again = run_study('SPY', BARS, SPOT, BOOK, COMPLETE,
                              strategy='williams', db=db)
        self.assertEqual(first['ledger_events'], {'recorded': 2, 'new': 2})
        self.assertEqual(again['ledger_events'], {'recorded': 2, 'new': 0})


class TripleRuleTests(unittest.TestCase):
    def test_triple_opportunity_without_chain_evidence(self):
        bars = triple_bars()
        entry, exit_ = bars[204].date, bars[206].date
        report = run_study('SPY', bars, {entry: bars[204].open}, {}, set(),
                           strategy='triple')
        (row,) = report['trace']
        self.assertEqual((row['entry'], row['exit']), (entry, exit_))
        self.assertAlmostEqual(row['proxy_net_usd'], 79.197538)
        self.assertEqual(row['option_status'], 'unresolved_chain')
        self.assertFalse(row['matched'])
        o = report['matched_outcomes']
        self.assertEqual(o['unmatched_reasons'], {'unresolved_chain': 1})
        self.assertIsNone(o['verdict'])
        c = report['chain_coverage']
        self.assertEqual((c['required'], c['present'], c['missing']), (3, 0, 3))


if __name__ == '__main__':
    unittest.main()
