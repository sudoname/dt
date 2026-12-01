import io
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from williams_r_capture import (
    Day, basis, opportunities, option_metrics, option_trade, quote_evidence,
    read_chain_csv, select_call, summarize,
)


def quote(bid=10, ask=10.5, bs=5, size=5, delta=.9):
    return {"bid": bid, "ask": ask, "bid_size": bs, "ask_size": size, "delta": delta}


def situation():
    row = {"symbol":"AAPL", "entry":"2025-01-02", "exit":"2025-01-07",
           "selection_spot_raw":100, "stock_100_share_gross":250}
    key = ("2025-02-01", 90.0)
    book = {("AAPL","2025-01-02","09:31:00"): {key:quote()},
            ("AAPL","2025-01-02","09:32:00"): {key:quote(9,10)},
            ("AAPL","2025-01-07","09:32:00"): {key:quote(12,13)}}
    return row, key, book, {("AAPL","2025-01-02")}


class OptionCaptureTests(unittest.TestCase):
    def test_identity_frozen_before_fill_and_budget(self):
        row, key, book, complete = situation()
        worse = (key[0], 91)
        book["AAPL",row["entry"],"09:31:00"][worse] = quote(delta=.89)
        book["AAPL",row["entry"],"09:32:00"][worse] = quote(1,2)
        fill = option_trade(row,book,complete,last_day=row["exit"])
        self.assertEqual((fill["strike"],fill["net_usd"]),(90,198))
        book["AAPL",row["entry"],"09:32:00"][key] = quote(49,50)
        miss = option_trade(row,book,complete,last_day=row["exit"])
        self.assertEqual((miss["status"],miss["net_usd"]),("miss_budget",0))

    def test_selection_delta_dte_and_standard_itm(self):
        row, key, _, _ = situation()
        chain = {("2025-02-02", 80):quote(delta=.90), key:quote(delta=.85),
                 (key[0], 101):quote(),(key[0], 85):quote(delta=.84)}
        self.assertEqual(select_call(chain,row), (key,"selected"))
        chain[key] = quote(delta=None)
        self.assertEqual(select_call(chain,row)[1], "unresolved_selection_delta")

    def test_partial_absent_and_untradable_observations(self):
        row,key,book,complete = situation()
        self.assertIsNone(option_trade(row,book,set(),last_day=row["exit"])["net_usd"])
        book["AAPL",row["entry"],"09:32:00"][key] = quote(size=0)
        self.assertEqual(option_trade(row,book,complete,last_day=row["exit"])["status"],"miss_entry_depth")
        del book["AAPL",row["entry"],"09:32:00"][key]
        self.assertIsNone(option_trade(row,book,complete,last_day=row["exit"])["net_usd"])
        book["AAPL",row["entry"],"09:31:00"][key] = quote(delta=.50)
        self.assertEqual(option_trade(row,book,complete,last_day=row["exit"])["status"],"miss_no_eligible_contract")

    def test_split_multiplier_and_exit_depth(self):
        row = {"symbol":"NVDA","entry":"2024-06-07","exit":"2024-06-11","selection_spot_raw":1000}
        key = ("2024-07-07",960)
        book = {("NVDA",row["entry"],"09:31:00"):{key:quote(40,42)},
                ("NVDA",row["entry"],"09:32:00"):{key:quote(40,44)},
                ("NVDA",row["exit"],"09:32:00"):{(key[0],96):quote(5,5.2,bs=10)}}
        complete = {("NVDA",row["entry"])}
        res = option_trade(row,book,complete,last_day=row["exit"])
        self.assertEqual((res["sale_contracts"],res["sale_strike"],res["net_usd"]),(10,96,589))
        book["NVDA",row["exit"],"09:32:00"][key[0],96]["bid_size"] = 9
        self.assertIsNone(option_trade(row,book,complete,last_day=row["exit"])["net_usd"])
        self.assertEqual(1000*basis("NVDA",row["entry"]),100*basis("NVDA",row["exit"]))

    def test_expiry_and_open_positions(self):
        row,key,book,complete = situation()
        row["exit"] = None
        self.assertEqual(option_trade(row,book,complete,last_day="2025-01-31")["status"],"open")
        row["exit"] = "2025-02-04"
        book["AAPL",key[0],"09:32:00"] = {key:quote(8,9)}
        res = option_trade(row,book,complete,last_day=row["exit"])
        self.assertEqual((res["sale_date"],res["net_usd"]),(key[0],-202))

    def test_aggregate_captures_real_losses_and_misses(self):
        rows = [{"stock_100_share_gross": g, "option":{"status":s,"net_usd":v}}
                for g,s,v in [(200,"closed",180),(100,"closed",-30),(100,"miss_budget",0),
                              (-100,"unresolved_exit",None)]]
        metrics = option_metrics(rows)
        self.assertEqual(metrics["upside_capture_pct"],37.5)
        self.assertEqual(metrics["outcome"],"unresolved")
        self.assertIsNone(metrics["net_usd"])
        rows[-1]["option"] = {"status":"closed","net_usd":-250}
        self.assertEqual(option_metrics(rows)["mean_net_usd_per_opportunity"],-25)
        self.assertEqual(option_metrics(rows)["outcome"],"did not meet both targets")
        on_target = [{"stock_100_share_gross":100, "option":{"status":"closed", "net_usd":80}}]
        self.assertEqual(option_metrics(on_target)["outcome"],"met both targets")
        rows[0]["option"] = {"status":"unresolved_chain","net_usd":None}
        self.assertIsNone(option_metrics(rows)["upside_capture_pct"])

    def test_next_morning_exit_and_cohort_boundary(self):
        dates = ["2024-12-26","2024-12-27","2024-12-30","2024-12-31","2025-01-02",
                 "2026-01-02"]
        ohlc = [(100,110,90,100),(100,110,90,90),(95,100,89,89.5),(97,126,95,121),
                (85,92,80,90),(90,95,89,92)]
        bars = [Day(d,*prices) for d,prices in zip(dates,ohlc)]
        spot = {b.date:b.open for b in bars}
        fill = {b.date:b.open + .25 for b in bars}
        rows,pending = opportunities("AAPL",bars,spot,fill)
        self.assertIsNone(pending)
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual((row["signal"],row["entry"],row["exit_signal"],row["exit"]),(dates[2], dates[3], dates[3], dates[4]))
        self.assertEqual(row["stock_100_share_gross"],-1200)
        prefix,_ = opportunities("AAPL",bars[:4],spot,fill)
        self.assertIsNone(prefix[0]["exit"])
        row["option"]={"status":"unresolved_chain","net_usd":None}
        stats=summarize(bars,rows)
        self.assertEqual(stats["train"]["next_open_to_signal_close"]["trades"],1)
        self.assertEqual(stats["validation"]["matched_shares"]["trades"],1)

    def test_native_snapshot_ingest_skips_wrong_minute_and_adjusted_roots(self):
        header = "underlying_symbol,root,option_type,quote_datetime,expiration,strike,bid,ask,bid_size,ask_size,delta\n"
        line = "AAPL,AAPL,C,2025-01-02 09:31:00,2025-02-01,90,9,10,2,3,0.9\n"
        text = header+line+line.replace("09:31","09:33")+line.replace("AAPL,AAPL","AAPL,AAPL1")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"native.zip"
            with ZipFile(p,"w") as z:
                z.writestr("native.csv",text)
            book,complete=quote_evidence([p],[])
            self.assertEqual(complete,{("AAPL","2025-01-02")})
            self.assertEqual(len(book),1)
            self.assertEqual(quote_evidence([],[p])[1],set())
        with self.assertRaisesRegex(ValueError,"conflicting"):
            read_chain_csv(io.StringIO(header+line+line.replace("9,10","9,11")),{})
