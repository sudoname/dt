import unittest
from datetime import date,timedelta
import tempfile
import json
from pathlib import Path

import numpy as np
import complementary_strategies as c


def sample(n=290):
    days=[date(2007,1,1)+timedelta(days=i) for i in range(n)]
    bars=np.tile([100.,101.,99.,100.],(n,len(c.ASSETS),1))
    return days,bars


class ComplementaryTests(unittest.TestCase):
    def test_indicator_and_next_open_execution(self):
        days,b=sample()
        b[253,:, :]=[100,101,89,89]
        b[254,:, :]=[95,102,94,102]
        b[255,:, :]=[93,104,92,102]
        self.assertEqual(c.williams_value(b[252,0],b[253,0]),-100)
        run=c.replay(days,b,253,257,c.ARMS[0],0)
        self.assertEqual(len(run["trades"]),len(c.ASSETS))
        t=run["trades"][0]
        self.assertEqual(t["entry_date"],days[254].isoformat())
        self.assertEqual(t["entry_price"],95)
        self.assertEqual(t["exit_date"],days[255].isoformat())
        self.assertEqual(t["exit_price"],93)
        self.assertAlmostEqual(run["daily"][-1]["equity"],c.CAPITAL*93/95)
        self.assertFalse(t["forced"])

    def test_future_mutation_does_not_change_signal_or_prior_equity(self):
        days,b=sample()
        b[253,:, :]=[100,101,89,89]
        before=c.replay(days,b,253,260,c.ARMS[0],5)
        b[258:,:, :]*=3
        after=c.replay(days,b,253,260,c.ARMS[0],5)
        self.assertEqual(before["daily"][:5],after["daily"][:5])
        self.assertTrue(c.next_signal(c.ARMS[0],days,b,253,0,False))

    def test_trend_month_end_only_and_lag(self):
        days,b=sample(350)
        i=next(j for j in range(253,340) if days[j].month!=days[j+1].month)
        b[i,:,:]=[105,111,104,110]
        self.assertTrue(c.next_signal(c.ARMS[1],days,b,i,0,False))
        self.assertFalse(c.next_signal(c.ARMS[1],days,b,i-1,0,False))
        b[i+1,:,:]=[120,121,119,120]
        run=c.replay(days,b,i-1,i+3,c.ARMS[1],5)
        self.assertEqual(run["trades"][0]["entry_price"],120)
        self.assertEqual(run["trades"][0]["entry_date"],days[i+1].isoformat())
        self.assertTrue(run["trades"][0]["forced"])

    def test_costs_and_benchmark_reconcile(self):
        days,b=sample()
        r=c.replay(days,b,253,260,"benchmark",5)
        capital=c.CAPITAL/len(c.ASSETS)
        expected=((capital-1)/1.0005*.9995-1)*len(c.ASSETS)
        self.assertAlmostEqual(r["daily"][-1]["equity"],expected)
        self.assertAlmostEqual(sum(t["pnl"] for t in r["trades"]),expected-c.CAPITAL)
        self.assertEqual(c.metrics(r)["natural_trades"],0)
        self.assertAlmostEqual(np.prod(1+c.returns(r))*c.CAPITAL,expected)

    def test_joint_blocks_identical_series(self):
        x=np.linspace(-.01,.02,25)
        r=c.inference(np.column_stack([x,x]),256)
        self.assertEqual(r[0],r[1])
        self.assertEqual(r[0]["p_adj"],min(1,r[0]["p"]*256))
        with self.assertRaises(ValueError):
            c.inference(np.column_stack([x,x]),1)

    def test_manifest_hash_and_missing_bar_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            d=date(2006,10,1)
            days=[]
            while d<=date(2008,1,8):
                if d.weekday()<5:
                    days.append(d.isoformat())
                d+=timedelta(days=1)
            (p/"sessions.csv").write_text("date\n"+"\n".join(days)+"\n")
            barfile=p/"bars.csv"
            header="date,symbol,open,high,low,close\n"
            records=[f"{d},{a},100,101,99,100\n" for d in days for a in c.ASSETS]
            barfile.write_text(header+"".join(records))
            manifest=dict(source="synthetic",adjustments="synthetic",calendar="synthetic",
                          availability="synthetic",reviewer="fixture",adjusted=True,
                          complete_calendar=True,independently_reviewed=True,
                          calendar_verified_through=days[-1],untouched_from="2027-01-01",
                          sha256={f:c.digest(p/f) for f in ("sessions.csv","bars.csv")})
            (p/"manifest.json").write_text(json.dumps(manifest))
            dates,bars,_=c.load_evidence(p)
            self.assertEqual(bars.shape,(len(dates),len(c.ASSETS),4))
            barfile.write_text(header+"".join(records[:-1]))
            with self.assertRaisesRegex(ValueError,"hash mismatch"):
                c.load_evidence(p)
            manifest["sha256"]["bars.csv"]=c.digest(barfile)
            (p/"manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError,"missing bars"):
                c.load_evidence(p)

    def test_missing_provenance_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"manifest.json").write_text(json.dumps({"source":"fixture"}))
            with self.assertRaisesRegex(ValueError,"BLOCKED"):
                c.load_evidence(p)


if __name__=="__main__":
    unittest.main()
