import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from forward_capture import Ledger
from paper_service import (Alpaca, Config, PaperService, SafetyHalt, State,
                           neural_exit_reason, neural_target_plan, opening_signal)
from paper_status import status
from paper_watchdog import check


NOW = datetime(2026, 11, 23, 14, 50, 20, tzinfo=timezone.utc)
CONTRACT = "SPY261125C00100000"
PUT = "SPY261125P00100000"


def bars(now=NOW):
    start = datetime(2026, 11, 23, 14, 30, tzinfo=timezone.utc)
    result = []
    for i in range(20):
        result.append({"t": (start + timedelta(minutes=i)).isoformat(), "o": 99.6,
                       "h": 100 if i < 15 else 101.2, "l": 99 if i < 15 else 99.7,
                       "c": 99.8 if i < 15 else (101 if i == 19 else 99.9), "v": 200})
    return result


class Broker:
    def __init__(self):
        self.now = NOW
        self.orders = {}
        self.positions = []
        self.market = True
        self.fail_submit = False
        self.post_count = 0
        self.cancel_count = 0
        self.option_time = NOW - timedelta(seconds=3)
        self.option_bid = 1.19
        self.option_ask = 1.21
        self.option_outage = False
        self.stock_bid = 100.98
        self.stock_ask = 101.02
        self.other_orders = []
        self.bars = bars()
        self.next_close = None

    def __call__(self, method, url, body, missing_ok):
        if url.endswith("/v2/account"):
            return {"id": "paper-account-1", "equity": "5000", "last_equity": "5000",
                    "buying_power": "5000"}
        if url.endswith("/v2/clock"):
            clock = {"is_open": self.market}
            if self.next_close:
                clock["next_close"] = self.next_close.isoformat()
            return clock
        if url.endswith("/v2/positions"):
            return self.positions
        if "/v2/orders:by_client_order_id?" in url:
            from urllib.parse import parse_qs, urlparse
            return self.orders.get(parse_qs(urlparse(url).query)["client_order_id"][0])
        if "/v2/orders?" in url:
            return self.other_orders + [o for o in self.orders.values() if o["status"] not in
                                        ("filled", "canceled", "rejected")]
        if "/v2/stocks/bars?" in url:
            return {"bars": {"SPY": self.bars}, "next_page_token": None}
        if "/v2/stocks/SPY/quotes/latest?" in url:
            return {"quote": {"t": (self.now - timedelta(seconds=2)).isoformat(),
                              "bp": self.stock_bid, "ap": self.stock_ask}}
        if "/v2/options/contracts?" in url:
            direction = "put" if "type=put" in url else "call"
            return {"option_contracts": [{"symbol": PUT if direction == "put" else CONTRACT,
                     "underlying_symbol": "SPY", "type": direction, "status": "active", "tradable": True,
                     "multiplier": "100", "strike_price": "100", "expiration_date": "2026-11-25"}]}
        if "/v1beta1/options/quotes/latest?" in url:
            if self.option_outage:
                raise RuntimeError("quote API unavailable")
            symbol = PUT if "SPY261125P" in url else CONTRACT
            return {"quotes": {symbol: {"t": self.option_time.isoformat(),
                      "bp": self.option_bid, "ap": self.option_ask, "bs": 50, "as": 50}}}
        if method == "POST" and url.endswith("/v2/orders"):
            self.post_count += 1
            order = {**body, "id": f"broker-order-{self.post_count}", "status": "new",
                     "filled_qty": "0"}
            self.orders[body["client_order_id"]] = order
            if self.fail_submit:
                raise TimeoutError("broker response lost after acceptance")
            return order
        if method == "DELETE" and "/v2/orders/" in url:
            self.cancel_count += 1
            return None
        raise AssertionError((method, url))


class UpForecast:
    def predict(self, bars, now, signal_at):
        return {"p_down": .1, "p_neutral": .1, "p_up": .8,
                "spot": 101.0, "predicted_spy_price": 102.0, "as_of": signal_at,
                "horizon_minutes": 60, "neutral_bps": 10}


class ResearchUpForecast(UpForecast):
    name = "lightgbm"

    def predict(self, bars, now, signal_at):
        return {**super().predict(bars, now, signal_at),
                "strategy": self.name, "model_sha256": "frozen-lightgbm-sha"}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "test.sqlite")
        self.broker = Broker()
        self.config = Config(enabled=True)
        self.service = PaperService(Alpaca("test", "test", self.broker), self.ledger,
                                    self.config, clock=lambda: self.broker.now)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def advance_quote(self, seconds, bid, ask=None):
        self.broker.now += timedelta(seconds=seconds)
        self.broker.option_time = self.broker.now - timedelta(seconds=2)
        self.broker.option_bid = bid
        self.broker.option_ask = ask if ask is not None else bid + .02

    def fill_entry(self, price="1.22", contract=CONTRACT):
        order = next(iter(self.broker.orders.values()))
        order.update(status="filled", filled_qty="1", filled_avg_price=price)
        self.broker.positions = [{"symbol": contract, "qty": "1", "qty_available": "1",
                                  "avg_entry_price": price}]
        return order

    def test_entry_reconcile_exit_and_exact_link(self):
        self.assertEqual(self.service.step(), "entry_submitted")
        self.assertEqual(self.broker.post_count, 1)
        entry = next(iter(self.broker.orders.values()))
        self.assertEqual(entry["type"], "limit")
        self.assertEqual(entry["side"], "buy")
        self.assertEqual(entry["position_intent"], "buy_to_open")
        self.fill_entry()
        self.advance_quote(15, .90)  # below the 25% hard stop on actual $1.22 fill
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.broker.post_count, 2)
        exit_order = list(self.broker.orders.values())[-1]
        self.assertEqual(exit_order["side"], "sell")
        self.assertEqual(exit_order["type"], "market")
        self.assertEqual(exit_order["position_intent"], "sell_to_close")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "trailing_stop")
        exit_order.update(status="filled", filled_qty="1")
        self.broker.positions = []
        self.broker.now += timedelta(seconds=15)
        self.service.step()
        links = [r for r in self.ledger.rows(component="broker") if r["kind"] == "order_link"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["payload"]["entry_order_ids"], [entry["id"]])
        self.assertEqual(links[0]["payload"]["exit_order_ids"], [exit_order["id"]])

    def test_research_arm_decision_is_separate_and_immutable(self):
        service = PaperService(Alpaca("test", "test", self.broker), self.ledger,
                               Config(enabled=False), clock=lambda: self.broker.now,
                               research_arms={"lightgbm": ResearchUpForecast()})
        self.assertEqual(service.step(), "observation_only")
        baseline = service.state.decision("SPY:2026-11-23:orb")
        research = service.state.decision("SPY:2026-11-23:orb:lightgbm")
        self.assertEqual(baseline["strategy"], "baseline")
        self.assertEqual(research["strategy"], "lightgbm")
        self.assertEqual(research["model_sha256"], "frozen-lightgbm-sha")
        self.assertEqual(research["action"], "trade")
        events = [row for row in self.ledger.rows(component="entry")
                  if row["kind"] == "strategy_decision"]
        self.assertEqual({row["candidate_id"] for row in events},
                         {"SPY:2026-11-23:orb", "SPY:2026-11-23:orb:lightgbm"})

    def test_early_close_flattens_before_actual_bell(self):
        self.assertEqual(self.service.step(), "entry_submitted")
        self.fill_entry()
        # Half day: 13:00 ET close. 12:46 ET is before the 15:45 rule but past
        # next_close minus 15 minutes, so the position must flatten now.
        self.broker.next_close = datetime(2026, 11, 23, 18, 0, tzinfo=timezone.utc)
        self.broker.now = datetime(2026, 11, 23, 17, 46, tzinfo=timezone.utc)
        self.broker.option_time = self.broker.now - timedelta(seconds=2)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "end_of_day")

    def test_uncertain_post_never_retries_even_if_broker_has_order(self):
        self.broker.fail_submit = True
        with self.assertRaises(SafetyHalt):
            self.service.step()
        self.assertEqual(self.broker.post_count, 1)
        self.broker.fail_submit = False
        self.assertEqual(self.service.step(), "waiting_for_entry_fill")
        self.assertEqual(self.broker.post_count, 1)

    def test_missing_reserved_order_halts(self):
        State(self.ledger).reserve("SPY:2026-11-23:orb", "entry", CONTRACT, 1,
                                   {"stop": 99, "target": 102, "signal_at": NOW.isoformat()}, NOW)
        with self.assertRaisesRegex(SafetyHalt, "manual reconciliation"):
            self.service.step()
        self.assertEqual(self.broker.post_count, 0)

    def test_stale_option_quote_and_foreign_position_block_entry(self):
        self.broker.option_time -= timedelta(minutes=2)
        with self.assertRaisesRegex(SafetyHalt, "stale"):
            self.service.step()
        self.assertEqual(self.broker.post_count, 0)
        self.broker.positions = [{"symbol": "AAPL", "qty": "1"}]
        with self.assertRaisesRegex(SafetyHalt, "outside positions"):
            self.service.step()

    def test_disabled_still_records_candidate(self):
        self.service.config = Config(enabled=False)
        self.assertEqual(self.service.step(), "observation_only")
        self.assertEqual(self.broker.post_count, 0)
        self.assertEqual(len([r for r in self.ledger.rows(component="entry")
                              if r["kind"] == "candidate"]), 1)

    def test_no_lookahead_and_missing_minute_abstains(self):
        self.assertIsNone(opening_signal(bars()[:19], NOW))
        self.assertIsNone(opening_signal(bars()[:10] + bars()[11:], NOW))
        plan = opening_signal(bars(), NOW)
        self.assertEqual(plan["signal_at"], "2026-11-23T14:50:00+00:00")
        self.assertEqual(plan["direction"], "call")
        self.assertFalse(plan["late"])

    def test_bearish_breakout_buys_put(self):
        self.broker.bars[-1].update(c=98.5, l=98.4, h=99.8)
        self.broker.stock_bid, self.broker.stock_ask = 98.48, 98.52
        self.assertEqual(opening_signal(self.broker.bars, self.broker.now)["direction"], "put")
        self.assertEqual(self.service.step(), "entry_submitted")
        order = next(iter(self.broker.orders.values()))
        self.assertEqual(order["symbol"], PUT)
        self.assertEqual(order["side"], "buy")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[0]["plan"]["direction"],
                         "put")
        self.fill_entry(contract=PUT)
        self.advance_quote(15, 1.84)
        self.assertEqual(self.service.step(), "exit_submitted")
        exit_order = list(self.broker.orders.values())[-1]
        self.assertEqual((exit_order["symbol"], exit_order["side"]), (PUT, "sell"))

    def test_trail_ratchets_persists_after_restart_then_sells(self):
        self.service.step()
        self.fill_entry()
        self.advance_quote(15, 1.35)  # +10.7%, activates a 20% trail
        self.assertEqual(self.service.step(), "position_open")
        first = self.ledger.db.execute("SELECT stop_bid FROM paper_trails").fetchone()[0]
        self.assertAlmostEqual(first, 1.08)
        self.advance_quote(15, 1.50)  # +23%, tightens to 10% from the peak
        self.config = Config(enabled=True, take_profit_pct=.15)
        self.service = PaperService(Alpaca("test", "test", self.broker), self.ledger,
                                    self.config, clock=lambda: self.broker.now)
        self.assertEqual(self.service.step(), "position_open")
        second = self.ledger.db.execute("SELECT stop_bid FROM paper_trails").fetchone()[0]
        self.assertAlmostEqual(second, 1.35)
        self.advance_quote(15, 1.40)
        self.assertEqual(self.service.step(), "position_open")
        self.assertAlmostEqual(self.ledger.db.execute("SELECT stop_bid FROM paper_trails").fetchone()[0],
                               second)
        self.advance_quote(15, 1.32)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "trailing_stop")

    def test_take_profit_on_actual_option_bid(self):
        self.service.step()
        self.fill_entry()
        self.advance_quote(15, 1.84)  # 50.8% over actual $1.22 fill
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "take_profit")

    def test_stale_option_quote_requests_protective_sell(self):
        self.service.step()
        self.fill_entry()
        self.broker.now += timedelta(minutes=1)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "option_quote_stale")

    def test_quote_api_outage_requests_protective_sell(self):
        self.service.step()
        self.fill_entry()
        self.broker.option_outage = True
        self.advance_quote(15, 1.20)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.service.state.intents(day="2026-11-23")[-1]["plan"]["exit_reason"],
                         "option_quote_stale")

    def test_partial_entry_cancels_remainder_before_exit(self):
        self.service.step()
        entry = self.fill_entry()
        entry["status"] = "partially_filled"
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "entry_partial_waiting_cancel")
        self.assertEqual((self.broker.cancel_count, self.broker.post_count), (1, 1))
        entry["status"] = "canceled"
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(self.broker.post_count, 2)

    def test_health_probe_reports_stale_and_errors(self):
        path = Path(self.tmp.name) / "test.sqlite"
        self.assertFalse(status(path, now=NOW)["healthy"])
        self.service.state.meta("paper_heartbeat", NOW.isoformat())
        self.service.state.meta("paper_health", "position_open")
        self.assertTrue(status(path, now=NOW)["healthy"])
        self.assertFalse(status(path, now=NOW + timedelta(minutes=2))["healthy"])
        self.service.state.meta("paper_health", "error:SafetyHalt")
        self.assertFalse(status(path, now=NOW)["healthy"])

    def test_watchdog_sends_one_alert_per_five_minutes(self):
        alerts = []
        db = Path(self.tmp.name) / "test.sqlite"
        state = Path(self.tmp.name) / "watchdog.json"
        check(db, state, now=NOW, send=alerts.append)
        check(db, state, now=NOW + timedelta(minutes=1), send=alerts.append)
        self.assertEqual(len(alerts), 1)
        check(db, state, now=NOW + timedelta(minutes=6), send=alerts.append)
        self.assertEqual(len(alerts), 2)

    def test_live_endpoint_configuration_is_rejected(self):
        with patch.dict("os.environ", {"ALPACA_PAPER_ENDPOINT": "https://api.alpaca.markets"}):
            with self.assertRaises(SafetyHalt):
                Config.environment()

    def test_share_order_cannot_be_submitted(self):
        with self.assertRaisesRegex(SafetyHalt, "only SPY option"):
            self.service.submit("SPY:2026-11-23:orb", "entry", "SPY", 1,
                                {}, self.broker.now, limit=100.0)
        self.assertEqual(self.broker.post_count, 0)

    def test_two_arms_same_contract_have_distinct_fills_and_exits(self):
        self.service.neural = UpForecast()
        self.assertEqual(self.service.step(), "entry_submitted")
        baseline_order = list(self.broker.orders.values())[-1]
        baseline_order.update(status="filled", filled_qty="1", filled_avg_price="1.22")
        self.broker.positions = [{"symbol": CONTRACT, "qty": "1", "qty_available": "1",
                                  "avg_entry_price": "1.22"}]
        self.advance_quote(15, 1.20)
        self.assertEqual(self.service.step(), "entry_submitted")
        neural_order = list(self.broker.orders.values())[-1]
        self.assertEqual(neural_order["symbol"], baseline_order["symbol"])
        neural_order.update(status="filled", filled_qty="1", filled_avg_price="1.32")
        self.broker.positions[0].update(qty="2", qty_available="2", avg_entry_price="1.27")
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        baseline_exit = list(self.broker.orders.values())[-1]
        self.assertEqual(baseline_exit["qty"], "1")
        baseline_plan = self.service.state.intents(day="2026-11-23")[-1]["plan"]
        self.assertEqual(baseline_plan["entry_fill_price"], 1.22)
        baseline_exit.update(status="filled", filled_qty="1", filled_avg_price=".89")
        self.broker.positions[0].update(qty="1", qty_available="1")
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        neural_exit = list(self.broker.orders.values())[-1]
        self.assertEqual(neural_exit["qty"], "1")
        neural_plan = self.service.state.intents(day="2026-11-23")[-1]["plan"]
        self.assertEqual(neural_plan["entry_fill_price"], 1.32)
        neural_exit.update(status="filled", filled_qty="1", filled_avg_price=".88")
        self.broker.positions = []
        self.advance_quote(15, .90)
        self.service.step()
        links = {r["candidate_id"]: r["payload"] for r in self.ledger.rows(component="broker")
                 if r["kind"] == "order_link"}
        self.assertEqual(links["SPY:2026-11-23:orb"]["entry_order_ids"],
                         [baseline_order["id"]])
        self.assertEqual(links["SPY:2026-11-23:orb:neural"]["entry_order_ids"],
                         [neural_order["id"]])
        self.assertEqual(links["SPY:2026-11-23:orb"]["exit_order_ids"],
                         [baseline_exit["id"]])
        self.assertEqual(links["SPY:2026-11-23:orb:neural"]["exit_order_ids"],
                         [neural_exit["id"]])

    def test_net_quantity_mismatch_halts_before_second_buy(self):
        self.service.neural = UpForecast()
        self.service.step()
        self.fill_entry()
        self.broker.positions[0]["qty"] = "2"
        with self.assertRaisesRegex(SafetyHalt, "net position"):
            self.service.step()
        self.assertEqual(self.broker.post_count, 1)

    def test_neural_exit_can_proceed_while_baseline_exit_is_pending(self):
        self.service.neural = UpForecast()
        self.service.step()
        first = list(self.broker.orders.values())[-1]
        first.update(status="filled", filled_qty="1", filled_avg_price="1.22")
        self.broker.positions = [{"symbol": CONTRACT, "qty": "1", "qty_available": "1",
                                  "avg_entry_price": "1.22"}]
        self.advance_quote(15, 1.20)
        self.service.step()
        second = list(self.broker.orders.values())[-1]
        second.update(status="filled", filled_qty="1", filled_avg_price="1.32")
        self.broker.positions[0].update(qty="2", qty_available="2")
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.broker.positions[0]["qty_available"] = "1"  # one sell is pending
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        self.assertEqual(list(self.broker.orders.values())[-1]["qty"], "1")

    def test_neural_abstention_is_recorded_and_never_copies_baseline(self):
        class Neutral:
            def predict(self, bars, now, signal_at):
                return {"p_down": .30, "p_neutral": .40, "p_up": .30}
        self.service.neural = Neutral()
        self.service.step()
        self.fill_entry()
        self.advance_quote(15, 1.20)
        self.assertEqual(self.service.step(), "position_open")
        self.assertEqual(self.broker.post_count, 1)
        abstentions = [r for r in self.ledger.rows(component="risk")
                       if r["candidate_id"].endswith(":neural") and r["kind"] == "abstain"]
        self.assertEqual(len(abstentions), 1)

    def test_neural_target_and_horizon_are_in_frozen_entry_plan(self):
        self.service.neural = UpForecast()
        self.service.step()
        self.fill_entry()
        self.advance_quote(15, 1.20)
        self.assertEqual(self.service.step(), "entry_submitted")
        neural = self.service.state.intents(day="2026-11-23")[-1]
        self.assertEqual(neural["candidate"], "SPY:2026-11-23:orb:neural")
        self.assertEqual(neural["plan"]["target_spy_price"], 102.0)
        self.assertEqual(neural["plan"]["target_at_utc"],
                         "2026-11-23T15:50:00+00:00")
        self.assertEqual(neural["plan"]["forecast"]["horizon_minutes"], 60)

    def test_neural_target_hit_exits_only_its_attributed_contract(self):
        self.service.neural = UpForecast()
        self.service.step()
        baseline = list(self.broker.orders.values())[-1]
        baseline.update(status="filled", filled_qty="1", filled_avg_price="1.22")
        self.broker.positions = [{"symbol": CONTRACT, "qty": "1", "qty_available": "1",
                                  "avg_entry_price": "1.22"}]
        self.advance_quote(15, 1.20)
        self.service.step()
        neural = list(self.broker.orders.values())[-1]
        neural.update(status="filled", filled_qty="1", filled_avg_price="1.32")
        self.broker.positions[0].update(qty="2", qty_available="2")
        self.broker.stock_bid, self.broker.stock_ask = 101.99, 102.01
        self.advance_quote(15, 1.20)  # No option stop or +50% take-profit.
        self.assertEqual(self.service.step(), "exit_submitted")
        exit_order = list(self.broker.orders.values())[-1]
        self.assertEqual(exit_order["qty"], "1")
        exit_intent = self.service.state.intents(day="2026-11-23")[-1]
        self.assertEqual(exit_intent["candidate"], "SPY:2026-11-23:orb:neural")
        self.assertEqual(exit_intent["plan"]["exit_reason"], "forecast_target_reached")
        self.assertEqual(exit_intent["plan"]["spy_mid_at_exit_decision"], 102.0)

    def test_neural_abstains_when_target_conflicts_or_has_already_passed(self):
        forecast = UpForecast().predict([], NOW, "2026-11-23T14:50:00+00:00")
        bad = {**forecast, "predicted_spy_price": 100.5}
        self.assertEqual(neural_target_plan(bad, forecast["as_of"])["direction"],
                         "abstain")
        self.service.neural = UpForecast()
        self.service.step()
        self.fill_entry()
        self.broker.stock_bid, self.broker.stock_ask = 101.99, 102.01
        self.advance_quote(15, 1.20)
        self.assertEqual(self.service.step(), "position_open")
        self.assertEqual(self.broker.post_count, 1)
        self.assertTrue(any(r["kind"] == "abstain" and
                            r["candidate_id"].endswith(":neural")
                            for r in self.ledger.rows(component="risk")))

    def test_neural_forecast_horizon_closes_even_without_target_quote(self):
        plan = neural_target_plan(UpForecast().predict([], NOW,
            "2026-11-23T14:50:00+00:00"), "2026-11-23T14:50:00+00:00")
        self.assertIsNone(neural_exit_reason(plan, NOW, 101.0))
        self.assertEqual(neural_exit_reason(plan, NOW + timedelta(minutes=60), None),
                         "forecast_horizon")

    def test_neural_put_target_and_near_target_abstention(self):
        signal_at = "2026-11-23T14:50:00+00:00"
        forecast = {"p_down": .8, "p_neutral": .1, "p_up": .1, "spot": 101.0,
                    "predicted_spy_price": 100.0, "as_of": signal_at,
                    "horizon_minutes": 60, "neutral_bps": 10}
        plan = neural_target_plan(forecast, signal_at)
        self.assertEqual(plan["direction"], "put")
        self.assertIsNone(neural_exit_reason(plan, NOW, 100.5))
        self.assertEqual(neural_exit_reason(plan, NOW, 100.0), "forecast_target_reached")
        plan = neural_target_plan({**forecast, "predicted_spy_price": 100.98},
                                  signal_at)
        self.assertEqual(plan["direction"], "abstain")

    def test_neural_horizon_submits_sell_after_baseline_has_closed(self):
        self.service.neural = UpForecast()
        self.service.step()
        baseline = list(self.broker.orders.values())[-1]
        baseline.update(status="filled", filled_qty="1", filled_avg_price="1.22")
        self.broker.positions = [{"symbol": CONTRACT, "qty": "1", "qty_available": "1",
                                  "avg_entry_price": "1.22"}]
        self.advance_quote(15, 1.20)
        self.service.step()
        neural = list(self.broker.orders.values())[-1]
        neural.update(status="filled", filled_qty="1", filled_avg_price="1.32")
        self.broker.positions[0].update(qty="2", qty_available="2")
        self.advance_quote(15, .90)
        self.assertEqual(self.service.step(), "exit_submitted")
        baseline_exit = list(self.broker.orders.values())[-1]
        baseline_exit.update(status="filled", filled_qty="1", filled_avg_price=".89")
        self.broker.positions[0].update(qty="1", qty_available="1")
        self.broker.now = datetime(2026, 11, 23, 15, 50, 20, tzinfo=timezone.utc)
        self.broker.option_time = self.broker.now - timedelta(seconds=2)
        self.broker.option_bid, self.broker.option_ask = 1.20, 1.22
        start = datetime(2026, 11, 23, 14, 30, tzinfo=timezone.utc)
        self.broker.bars.extend({"t": (start + timedelta(minutes=i)).isoformat(),
                                 "o": 101, "h": 101.2, "l": 100.8, "c": 101,
                                 "v": 200} for i in range(20, 80))
        self.assertEqual(self.service.step(), "exit_submitted")
        exit_intent = self.service.state.intents(day="2026-11-23")[-1]
        self.assertEqual(exit_intent["candidate"], "SPY:2026-11-23:orb:neural")
        self.assertEqual(exit_intent["plan"]["exit_reason"], "forecast_horizon")


if __name__ == "__main__":
    unittest.main()
