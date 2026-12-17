import unittest
from structural_daily import daily


class Daily(unittest.TestCase):
    def test_signal_uses_prior_close(self):
        rows = [(i,{a:(100+i,100+i) for a in ("GLD","TLT","SPY")}) for i in range(256)]
        first = daily(rows)[0][1]
        rows[253][1]["SPY"] = (353,1)
        changed = daily(rows)
        for arm in ("trend-sma200","trend-mom252","cross-asset"):
            self.assertEqual(first[arm],changed[0][1][arm])
        self.assertEqual(changed[1][1]["trend-sma200"][2],0)
        self.assertLess(daily(rows,10)[0][1]["buy_hold"][0],first["buy_hold"][0])
        self.assertRaises(ValueError,daily,rows[::-1])
