import unittest

from mean_reversion_calls import replay_calls
from williams_r_study import Day


class CallReplayTests(unittest.TestCase):
    def test_values_contract_at_captured_ask_and_bid(self):
        dates = ['2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08']
        bars = [Day(dates[0], 99, 100, 90, 99), Day(dates[1], 99, 100, 90, 90),
                Day(dates[2], 92, 103, 90, 102), Day(dates[3], 101, 103, 99, 102)]
        key = ('2026-02-06', 80)
        quote = {'bid': 12, 'ask': 13, 'bid_size': 1, 'ask_size': 1, 'delta': .90}
        book = {('SPY', dates[2], '09:31:00'): {key: quote},
                ('SPY', dates[2], '09:32:00'): {key: quote},
                ('SPY', dates[3], '09:32:00'): {key: {**quote, 'bid': 20, 'ask': 21}}}
        spot = {dates[2]: 92}
        complete = {('SPY', dates[2])}
        report = replay_calls('SPY', bars, spot, book, complete, 'williams')
        self.assertEqual(report['status_counts'], {'closed': 1})
        self.assertEqual(report['priced_closed_net_usd'], 698)
        report = replay_calls('SPY', bars, spot, book, set(), 'williams')
        self.assertEqual(report['status_counts'], {'unresolved_chain': 1})
        self.assertIsNone(report['priced_closed_net_usd'])
