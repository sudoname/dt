"""SPY opening-range paper options service. Never connects to a live trading host.

The service polls Alpaca market data and broker state, saves intent before each
order, and reconciles by client_order_id after crashes or uncertain responses.
An uncertain submission is NEVER retried automatically.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from forward_capture import Ledger, collect_paper_activities, load_paper_env, stamp, utc_now

PAPER = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
ET = ZoneInfo("America/New_York")
OCC = re.compile(r"^SPY\d{6}[CP]\d{8}$")
TERMINAL = {"filled", "canceled", "expired", "rejected", "done_for_day"}


class SafetyHalt(RuntimeError):
    """Do not place a new order until the operator resolves this condition."""


def finite(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def flag(name, default="0"):
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Config:
    enabled: bool = False
    stock_feed: str = "iex"
    option_feed: str = "indicative"
    max_quote_age: int = 30
    poll_seconds: int = 15
    max_premium: float = 200.0
    max_daily_loss: float = 100.0
    max_spread_ratio: float = 0.20
    entry_buffer: float = 0.02
    entry_order_age: int = 90
    max_exit_attempts: int = 3
    hard_stop_pct: float = 0.25
    trail_activate_pct: float = 0.10
    trail_pct: float = 0.20
    trail_tighten_at_pct: float = 0.20
    trail_tight_pct: float = 0.10
    take_profit_pct: float = 0.50
    webhook: str = ""

    @classmethod
    def environment(cls):
        endpoint = os.getenv("ALPACA_PAPER_ENDPOINT", PAPER).rstrip("/")
        if endpoint != PAPER:
            raise SafetyHalt("ALPACA_PAPER_ENDPOINT must be the Alpaca paper trading host")
        c = cls(enabled=flag("PAPER_ORDERS_ENABLED"),
                stock_feed=os.getenv("PAPER_STOCK_FEED", "iex"),
                option_feed=os.getenv("PAPER_OPTION_FEED", "indicative"),
                max_quote_age=int(os.getenv("PAPER_MAX_QUOTE_AGE_SECONDS", "30")),
                poll_seconds=int(os.getenv("PAPER_POLL_SECONDS", "15")),
                max_premium=float(os.getenv("PAPER_MAX_PREMIUM", "200")),
                max_daily_loss=float(os.getenv("PAPER_MAX_DAILY_LOSS", "100")),
                max_spread_ratio=float(os.getenv("PAPER_MAX_SPREAD_RATIO", "0.20")),
                entry_buffer=float(os.getenv("PAPER_ENTRY_BUFFER", "0.02")),
                entry_order_age=int(os.getenv("PAPER_ENTRY_ORDER_AGE_SECONDS", "90")),
                hard_stop_pct=float(os.getenv("PAPER_OPTION_HARD_STOP_PCT", "0.25")),
                trail_activate_pct=float(os.getenv("PAPER_TRAIL_ACTIVATE_PCT", "0.10")),
                trail_pct=float(os.getenv("PAPER_TRAIL_PCT", "0.20")),
                trail_tighten_at_pct=float(os.getenv("PAPER_TRAIL_TIGHTEN_AT_PCT", "0.20")),
                trail_tight_pct=float(os.getenv("PAPER_TRAIL_TIGHT_PCT", "0.10")),
                take_profit_pct=float(os.getenv("PAPER_TAKE_PROFIT_PCT", "0.50")),
                webhook=os.getenv("PAPER_ALERT_WEBHOOK_URL", ""))
        if (c.stock_feed not in {"iex", "sip"} or c.option_feed not in {"indicative", "opra"}
                or not 1 <= c.max_quote_age <= 900 or not 5 <= c.poll_seconds <= 120
                or not 1 <= c.max_premium <= 10000 or not 1 <= c.max_daily_loss <= 10000
                or not 0 < c.max_spread_ratio <= 1 or not 0 <= c.entry_buffer <= .25
                or not 30 <= c.entry_order_age <= 3600
                or not 0 < c.hard_stop_pct < 1
                or not 0 < c.trail_activate_pct < c.trail_tighten_at_pct < c.take_profit_pct <= 2
                or not 0 < c.trail_tight_pct < c.trail_pct < 1):
            raise ValueError("invalid paper service risk/feed configuration")
        if c.webhook and not c.webhook.startswith("https://"):
            raise ValueError("alert webhook must use HTTPS")
        return c


class Alpaca:
    def __init__(self, key, secret, transport=None):
        if not key or not secret:
            raise SafetyHalt("paper API key and secret are required")
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                        "Accept": "application/json", "Content-Type": "application/json"}
        self.transport = transport

    def request(self, host, method, path, *, params=None, body=None, missing_ok=False):
        if host not in (PAPER, DATA) or not path.startswith("/") or "//" in path:
            raise SafetyHalt("unapproved Alpaca host or path")
        url = host + path + ("?" + urllib.parse.urlencode(params) if params else "")
        if self.transport:
            return self.transport(method, url, body, missing_ok)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=self.headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            if missing_ok and exc.code == 404:
                return None
            raise RuntimeError(f"Alpaca {method} {path} returned HTTP {exc.code}") from exc

    def broker(self, path, *, params=None):
        return self.request(PAPER, "GET", path, params=params)

    def data(self, path, *, params=None):
        return self.request(DATA, "GET", path, params=params)

    def by_client_id(self, cid):
        return self.request(PAPER, "GET", "/v2/orders:by_client_order_id",
                            params={"client_order_id": cid}, missing_ok=True)

    def submit(self, body):
        return self.request(PAPER, "POST", "/v2/orders", body=body)

    def cancel(self, order_id):
        return self.request(PAPER, "DELETE", "/v2/orders/" + urllib.parse.quote(str(order_id), safe=""))


class State:
    def __init__(self, ledger):
        self.ledger = ledger
        self.db = ledger.db
        self.db.execute("CREATE TABLE IF NOT EXISTS paper_intents ("
                        "client_order_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, "
                        "phase TEXT NOT NULL, contract TEXT NOT NULL, qty INTEGER NOT NULL, "
                        "created_at TEXT NOT NULL, plan_json TEXT NOT NULL, "
                        "order_json TEXT, UNIQUE(candidate_id,phase))")
        self.db.execute("CREATE TABLE IF NOT EXISTS paper_trails ("
                        "candidate_id TEXT PRIMARY KEY, contract TEXT NOT NULL, "
                        "entry_price REAL NOT NULL, peak_bid REAL NOT NULL, "
                        "stop_bid REAL NOT NULL, updated_at TEXT NOT NULL)")
        self.db.commit()

    def intents(self, day=None, since=None):
        sql = "SELECT client_order_id,candidate_id,phase,contract,qty,created_at,plan_json,order_json FROM paper_intents"
        args = []
        if day:
            sql += " WHERE candidate_id LIKE ?"
            args.append(f"SPY:{day}:%")
        elif since:
            sql += " WHERE created_at>=?"
            args.append(stamp(since.isoformat()))
        rows = self.db.execute(sql + " ORDER BY created_at", args)
        return [dict(zip(("cid", "candidate", "phase", "contract", "qty", "created",
                          "plan", "order"), (r[0], r[1], r[2], r[3], r[4], r[5],
                                            json.loads(r[6]), json.loads(r[7]) if r[7] else None)))
                for r in rows]

    def reserve(self, candidate, phase, contract, qty, plan, now):
        # Persist before HTTP POST. A crash/timeout may have created an order.
        cid = "dt11-" + uuid.uuid4().hex
        self.db.execute("INSERT INTO paper_intents VALUES (?,?,?,?,?,?,?,NULL)",
                        (cid, candidate, phase, contract, qty, stamp(now.isoformat()),
                         json.dumps(plan, sort_keys=True)))
        self.db.commit()
        return cid

    def observe(self, cid, order):
        if not isinstance(order, dict) or order.get("client_order_id") != cid or not order.get("id"):
            raise SafetyHalt("broker order identity did not match reserved intent")
        self.db.execute("UPDATE paper_intents SET order_json=? WHERE client_order_id=?",
                        (json.dumps(order, sort_keys=True), cid))
        self.db.commit()

    def meta(self, key, value):
        self.db.execute("INSERT INTO meta(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, str(value)))
        self.db.commit()

    def trail(self, candidate, contract, entry_price, bid, config, now):
        """Persist a monotone stop before making an exit decision."""
        prior = self.db.execute("SELECT contract,peak_bid,stop_bid FROM paper_trails "
                                "WHERE candidate_id=?", (candidate,)).fetchone()
        if prior and prior[0] != contract:
            raise SafetyHalt("trailing state contract mismatch")
        peak = max(bid, prior[1] if prior else bid)
        stop = entry_price * (1 - config.hard_stop_pct)
        if peak >= entry_price * (1 + config.trail_activate_pct):
            pct = (config.trail_tight_pct if peak >= entry_price *
                   (1 + config.trail_tighten_at_pct) else config.trail_pct)
            stop = max(stop, peak * (1 - pct))
        if prior:
            stop = max(stop, prior[2])
        self.db.execute("INSERT INTO paper_trails VALUES (?,?,?,?,?,?) "
                        "ON CONFLICT(candidate_id) DO UPDATE SET "
                        "peak_bid=excluded.peak_bid, stop_bid=excluded.stop_bid, "
                        "entry_price=excluded.entry_price, updated_at=excluded.updated_at",
                        (candidate, contract, entry_price, peak, stop, stamp(now.isoformat())))
        self.db.commit()
        return {"entry_price": entry_price, "bid": bid, "peak_bid": peak,
                "stop_bid": stop, "profit_target_bid": entry_price *
                (1 + config.take_profit_pct)}


def quote_prices(quote, now, age):
    bid, ask = finite(quote.get("bp")), finite(quote.get("ap"))
    ts = quote.get("t")
    if not ts or bid is None or ask is None or bid <= 0 or ask < bid:
        raise SafetyHalt("option quote has no valid two-sided market")
    lag = (now - datetime.fromisoformat(stamp(ts))).total_seconds()
    if lag < -2 or lag > age:
        raise SafetyHalt("option quote is stale or future-dated")
    return bid, ask


def opening_signal(bars, now):
    """Only completed, consecutive 1-minute bars can form a 15/5-minute ORB."""
    local = now.astimezone(ET)
    day = local.date()
    first = datetime.combine(day, dtime(9, 30), ET)
    by_minute = {}
    for b in bars:
        start = datetime.fromisoformat(stamp(b["t"]))
        idx = int((start - first.astimezone(timezone.utc)).total_seconds() // 60)
        if 0 <= idx < 90 and start + timedelta(minutes=1) <= now:
            by_minute[idx] = b
    if not all(i in by_minute for i in range(20)):
        return None
    high = max(finite(by_minute[i].get("h")) or 0 for i in range(15))
    low = min(finite(by_minute[i].get("l")) or 0 for i in range(15))
    if low <= 0 or high <= low:
        raise SafetyHalt("opening range is invalid")
    for end in range(19, 90, 5):
        if end not in by_minute or not all(i in by_minute for i in range(end + 1)):
            return None
        close = finite(by_minute[end].get("c")) or 0
        if close > high or (close > 0 and close < low):
            completed = first + timedelta(minutes=end + 1)
            return {"direction": "call" if close > high else "put",
                    "range_high": high, "range_low": low,
                    "signal_at": completed.astimezone(timezone.utc).isoformat(),
                    "late": (now - completed.astimezone(timezone.utc)).total_seconds() > 65}
    return None


class PaperService:
    def __init__(self, api, ledger, config, *, clock=utc_now):
        self.api, self.ledger, self.config, self.clock = api, ledger, config, clock
        self.state = State(ledger)

    def event(self, component, kind, payload, candidate=None, event_id=None, source_at=None):
        self.ledger.append(component, kind, payload, candidate_id=candidate,
                           source="paper_service", observed_at=self.clock().isoformat(),
                           source_at=source_at, event_id=event_id)

    def alert(self, message, candidate=None):
        now = self.clock()
        # Preserve every occurrence locally, but avoid flooding a webhook during an outage.
        key = "alert_last:" + str(hash(message))
        last = self.ledger.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        send = not last or (now - datetime.fromisoformat(last[0])).total_seconds() >= 300
        payload = {"message": message, "at": now.isoformat(), "delivery": "local"}
        self.event("alerts", "service_alert", payload, candidate)
        print(json.dumps({"level": "alert", **payload}), flush=True)
        if self.config.webhook and send:
            self.state.meta(key, now.isoformat())
            try:
                data = json.dumps({"text": "dt11 paper: " + message}).encode()
                req = urllib.request.Request(self.config.webhook, data=data,
                                             headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=8) as response:
                    if response.status >= 300:
                        raise RuntimeError(f"webhook HTTP {response.status}")
                self.event("alerts", "delivery", {"message": message, "status": "delivered"}, candidate)
            except Exception as exc:
                self.event("alerts", "delivery", {"message": message, "status": "failed",
                                                   "error_type": type(exc).__name__}, candidate)

    def reconcile(self, intents):
        for intent in intents:
            order = self.api.by_client_id(intent["cid"])
            if order is None:
                raise SafetyHalt("reserved order is absent at broker; manual reconciliation required: " + intent["cid"])
            self.state.observe(intent["cid"], order)
        return self.state.intents()

    def submit(self, candidate, phase, contract, qty, plan, now, *, limit=None):
        if not OCC.fullmatch(contract) or (phase != "entry" and not phase.startswith("exit")) or qty < 1:
            raise SafetyHalt("paper service accepts only SPY option orders")
        if not self.config.enabled:
            self.event("risk", "observation_only", {"reason": "paper orders disabled"}, candidate)
            return None
        cid = self.state.reserve(candidate, phase, contract, qty, plan, now)
        body = {"symbol": contract, "qty": str(qty), "side": "buy" if phase == "entry" else "sell",
                "position_intent": "buy_to_open" if phase == "entry" else "sell_to_close",
                "type": "limit" if limit is not None else "market", "time_in_force": "day",
                "client_order_id": cid}
        if limit is not None:
            body["limit_price"] = f"{limit:.2f}"
        try:
            result = self.api.submit(body)
            self.state.observe(cid, result)
        except Exception:
            # Do not retry; broker may have accepted it before our connection failed.
            raise SafetyHalt("order outcome uncertain; reconcile client ID: " + cid) from None
        self.event("broker", "order_submitted", {"order": result, "phase": phase}, candidate)
        return result

    def bars(self, now, day):
        start = datetime.combine(day, dtime(9, 30), ET).astimezone(timezone.utc)
        if now - timedelta(minutes=1) < start:
            return []
        result = self.api.data("/v2/stocks/bars", params={"symbols": "SPY", "timeframe": "1Min",
            "start": start.isoformat(), "end": (now - timedelta(minutes=1)).isoformat(),
            "feed": self.config.stock_feed, "limit": 500})
        if result.get("next_page_token"):
            raise SafetyHalt("SPY bar response truncated")
        bars = result.get("bars", {}).get("SPY", [])
        if not isinstance(bars, list):
            raise SafetyHalt("SPY bar response invalid")
        for b in bars:
            begin = datetime.fromisoformat(stamp(b["t"]))
            if begin + timedelta(minutes=1) > now:
                continue
            self.event("scanner", "market_bar", {"symbol": "SPY", "bar_start_utc": b["t"],
                "open": b.get("o"), "high": b.get("h"), "low": b.get("l"), "close": b.get("c"),
                "volume": b.get("v"), "feed": "alpaca_" + self.config.stock_feed},
                f"SPY:{day}:orb", event_id="alpaca_bar:" + self.config.stock_feed + ":" + b["t"])
        return bars

    def stock_mid(self, now):
        result = self.api.data("/v2/stocks/SPY/quotes/latest", params={"feed": self.config.stock_feed})
        bid, ask = quote_prices(result.get("quote") or {}, now, self.config.max_quote_age)
        return (bid + ask) / 2

    def contract(self, day, stock_price, direction):
        if direction not in {"call", "put"}:
            raise SafetyHalt("unknown option direction")
        params = {"underlying_symbols": "SPY", "type": direction, "status": "active",
                  "expiration_date_gte": (day + timedelta(days=1)).isoformat(),
                  "expiration_date_lte": (day + timedelta(days=7)).isoformat(),
                  "strike_price_gte": f"{stock_price-5:.2f}",
                  "strike_price_lte": f"{stock_price+5:.2f}", "limit": 1000}
        items = []
        for _ in range(5):
            response = self.api.broker("/v2/options/contracts", params=params)
            items.extend(response.get("option_contracts", []))
            token = response.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
        else:
            raise SafetyHalt("option chain pagination limit reached")
        letter = "C" if direction == "call" else "P"
        eligible = [c for c in items if OCC.fullmatch(c.get("symbol", "")) and
                    c["symbol"][9] == letter and c.get("underlying_symbol") == "SPY" and
                    c.get("type") == direction and
                    c.get("tradable") is True and c.get("status") == "active" and
                    finite(c.get("multiplier")) == 100 and finite(c.get("strike_price")) is not None]
        if not eligible:
            raise SafetyHalt("no eligible standard SPY " + direction)
        return min(eligible, key=lambda c: (c["expiration_date"],
                    abs(float(c["strike_price"]) - stock_price), c["symbol"]))["symbol"]

    def option_quote(self, contract, now, candidate):
        result = self.api.data("/v1beta1/options/quotes/latest",
                               params={"symbols": contract, "feed": self.config.option_feed})
        quote = result.get("quotes", {}).get(contract) or {}
        self.event("scanner", "option_quote", {"contract": contract, "feed": self.config.option_feed,
                    "quote": quote}, candidate, event_id="option_quote:" + contract + ":" +
                    str(quote.get("t", now.isoformat())) + ":" + self.config.option_feed,
                    source_at=quote.get("t"))
        return quote_prices(quote, now, self.config.max_quote_age)

    def maybe_link(self, candidate, intents, positions, open_orders):
        if any(i["candidate"] == candidate and i["contract"] in {p.get("symbol") for p in positions}
               for i in intents) or any(o.get("client_order_id") == i["cid"] for o in open_orders
                                 for i in intents if i["candidate"] == candidate):
            return
        own = [i for i in intents if i["candidate"] == candidate]
        entries = [i["order"]["id"] for i in own if i["phase"] == "entry" and i["order"]]
        exits = [i["order"]["id"] for i in own if i["phase"].startswith("exit") and i["order"]]
        if not entries or not exits:
            return
        self.event("broker", "order_link", {"account": "paper", "symbol": own[0]["contract"],
                   "entry_order_ids": entries, "exit_order_ids": exits}, candidate,
                   event_id="paper_order_link:" + candidate)

    def step(self):
        now = self.clock()
        day = now.astimezone(ET).date()
        candidate = f"SPY:{day}:orb"
        account = self.api.broker("/v2/account")
        expected = os.getenv("PAPER_EXPECTED_ACCOUNT_ID")
        if expected and account.get("id") != expected:
            raise SafetyHalt("paper account ID does not match configured account")
        self.ledger.lock_paper_account(account.get("id"))
        market = self.api.broker("/v2/clock")
        positions = self.api.broker("/v2/positions")
        open_orders = self.api.broker("/v2/orders", params={"status": "open", "limit": 500})
        if not isinstance(positions, list) or not isinstance(open_orders, list):
            raise SafetyHalt("positions or orders response invalid")
        intents = self.reconcile(self.state.intents(since=now - timedelta(days=14)))
        self.event("broker", "account_snapshot", {"equity": account.get("equity"),
             "last_equity": account.get("last_equity"), "buying_power": account.get("buying_power"),
             "positions": positions, "open_orders": open_orders, "market_open": market.get("is_open")}, candidate)
        for linked_candidate in {i["candidate"] for i in intents}:
            self.maybe_link(linked_candidate, intents, positions, open_orders)
        if not market.get("is_open"):
            if positions:
                self.alert("paper positions remain while market is closed", candidate)
            return "closed"
        local = now.astimezone(ET)
        if local.time() < dtime(9, 30) or local.time() >= dtime(16):
            return "outside_regular_hours"
        today_entries = [i for i in intents if i["phase"] == "entry" and i["candidate"] == candidate]
        active_entries = [i for i in intents if i["phase"] == "entry" and
                          any(p.get("symbol") == i["contract"] for p in positions)]
        entries = active_entries or today_entries
        if active_entries and active_entries[0]["candidate"] != candidate:
            candidate = active_entries[0]["candidate"]
        exits = [i for i in intents if i["phase"].startswith("exit") and i["candidate"] == candidate]
        if len(entries) > 1:
            raise SafetyHalt("multiple entries for one candidate")
        owned_contracts = {i["contract"] for i in entries}
        foreign = [p for p in positions if p.get("symbol") not in owned_contracts]
        if foreign or any(o.get("client_order_id") not in {i["cid"] for i in intents}
                          for o in open_orders):
            raise SafetyHalt("dedicated paper account has outside positions or orders")
        loss = (finite(account.get("last_equity")) or 0) - (finite(account.get("equity")) or 0)
        if not finite(account.get("equity")) or not finite(account.get("last_equity")):
            raise SafetyHalt("paper equity unavailable")
        risk_hit = loss >= self.config.max_daily_loss or candidate != f"SPY:{day}:orb"
        bars = self.bars(now, day)
        newest_complete = max((datetime.fromisoformat(stamp(b["t"])) + timedelta(minutes=1)
                               for b in bars), default=None)
        if local.time() >= dtime(9, 33) and (
                newest_complete is None or (now - newest_complete).total_seconds() > 180):
            risk_hit = True
            self.alert("SPY bar feed stale; block entry and request exit of managed position", candidate)
        pos = [p for p in positions if p.get("symbol") in owned_contracts]
        if len(pos) > 1:
            raise SafetyHalt("multiple strategy positions")
        if entries:
            entry = entries[0]
            order = entry["order"]
            if order.get("status") not in TERMINAL and (now - datetime.fromisoformat(entry["created"])).total_seconds() > self.config.entry_order_age:
                self.api.cancel(order["id"])
                self.event("broker", "entry_cancel_requested", {"order_id": order["id"]}, candidate)
                return "entry_cancel_requested"
            option_bid = None
            try:
                option_bid, _option_ask = self.option_quote(entry["contract"], now, candidate)
            except Exception as exc:
                # A quote API outage must not leave a held option unmanaged.
                self.event("risk", "position_quote_unavailable", {"reason": str(exc)}, candidate)
            if not pos:
                if exits:
                    return "closed_position"
                if order.get("status") == "filled":
                    raise SafetyHalt("filled entry has no position or matching exit; inspect expiry/assignment")
                return "waiting_for_entry_fill" if order.get("status") not in TERMINAL else "no_fill"
            if order.get("status") not in TERMINAL:
                # A partial fill is a real position. Cancel the remaining buy
                # immediately, then manage the held contracts after confirmation.
                if pos:
                    self.api.cancel(order["id"])
                    self.event("broker", "entry_remainder_cancel_requested",
                               {"order_id": order["id"]}, candidate)
                return "entry_partial_waiting_cancel"
            if any(o.get("symbol") == entry["contract"] for o in open_orders):
                return "exit_order_pending"
            entry_price = finite(order.get("filled_avg_price")) or finite(pos[0].get("avg_entry_price"))
            close_reason = ("end_of_day" if local.time() >= dtime(15, 45) else
                            "risk_limit_or_data_stale" if risk_hit else
                            "option_quote_stale" if option_bid is None else
                            "entry_fill_price_missing" if entry_price is None or entry_price <= 0 else None)
            if close_reason is None:
                # An open position keeps the exit rule recorded at its entry.
                frozen = replace(self.config, **{name: entry["plan"].get(name, getattr(self.config, name))
                    for name in ("hard_stop_pct", "trail_activate_pct", "trail_pct",
                                 "trail_tighten_at_pct", "trail_tight_pct", "take_profit_pct")})
                trail = self.state.trail(candidate, entry["contract"], entry_price,
                                         option_bid, frozen, now)
                self.event("exit", "trail_update", {"contract": entry["contract"],
                           "direction": entry["plan"].get("direction"), **trail}, candidate)
                if option_bid <= trail["stop_bid"]:
                    close_reason = "trailing_stop"
                elif option_bid >= trail["profit_target_bid"]:
                    close_reason = "take_profit"
            if close_reason and len(exits) < self.config.max_exit_attempts:
                qty = finite(pos[0].get("qty_available"))
                if qty is None or not qty.is_integer() or qty < 1:
                    raise SafetyHalt("broker does not report sellable whole contract quantity")
                plan = {**entry["plan"], "exit_reason": close_reason,
                        "entry_fill_price": entry_price, "option_bid_at_decision": option_bid}
                self.event("exit", "sell_decision", plan, candidate)
                self.submit(candidate, "exit" + str(len(exits) + 1), entry["contract"], int(qty),
                            plan, now)  # paper market sell; record broker fill separately
                return "exit_submitted"
            if close_reason:
                raise SafetyHalt("exit attempt limit reached while position remains")
            return "position_open"
        if today_entries:
            return "already_attempted_today"
        if local.time() < dtime(9, 50) or local.time() >= dtime(11, 1):
            return "outside_entry_window"
        signal = opening_signal(bars, now)
        if not signal:
            return "waiting_for_signal"
        self.event("entry", "candidate", signal, candidate, event_id="paper_candidate:" + candidate)
        if signal["late"]:
            self.event("risk", "abstain", {"reason": "signal arrived late"}, candidate)
            return "late_signal"
        price = self.stock_mid(now)
        midpoint = (signal["range_high"] + signal["range_low"]) / 2
        if (signal["direction"] == "call" and price <= midpoint or
                signal["direction"] == "put" and price >= midpoint):
            return "invalid_underlying_entry"
        symbol = self.contract(day, price, signal["direction"])
        bid, ask = self.option_quote(symbol, now, candidate)
        if risk_hit or account.get("trading_blocked") or account.get("account_blocked"):
            self.event("risk", "abstain", {"reason": "daily loss or account block"}, candidate)
            return "risk_blocked"
        if (ask - bid) / ask > self.config.max_spread_ratio:
            self.event("risk", "abstain", {"reason": "option spread too wide"}, candidate)
            return "spread_blocked"
        limit = round(ask + min(self.config.entry_buffer, ask * .05) + 1e-9, 2)
        buying_power = finite(account.get("buying_power"))
        if buying_power is None or limit * 100 > min(self.config.max_premium, buying_power):
            self.event("risk", "abstain", {"reason": "premium/buying power cap"}, candidate)
            return "premium_blocked"
        plan = {**signal, "entry_mid": price,
                "contract": symbol, "option_feed": self.config.option_feed, "option_bid": bid,
                "option_ask": ask, "option_entry_limit": limit,
                "hard_stop_pct": self.config.hard_stop_pct,
                "trail_activate_pct": self.config.trail_activate_pct,
                "trail_pct": self.config.trail_pct,
                "trail_tighten_at_pct": self.config.trail_tighten_at_pct,
                "trail_tight_pct": self.config.trail_tight_pct,
                "take_profit_pct": self.config.take_profit_pct}
        self.event("exit", "plan", {"option_contract": symbol,
                    "direction": signal["direction"], "paper_option_exit_rules": plan}, candidate,
                   event_id="paper_exit_plan:" + candidate)
        self.event("risk", "approved" if self.config.enabled else "paper_disabled", plan, candidate)
        if not self.config.enabled:
            return "observation_only"
        self.submit(candidate, "entry", symbol, 1, plan, now, limit=limit)
        return "entry_submitted"

class SingleInstance:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                if not self.handle.read(1):
                    self.handle.write(b"0")
                    self.handle.flush()
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            self.handle.close()
            raise SafetyHalt("another paper service owns the ledger lock") from exc
        return self

    def __exit__(self, *_):
        self.handle.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=Path("data/forward_evidence.sqlite"))
    ap.add_argument("--once", action="store_true", help="single broker reconciliation and strategy cycle")
    args = ap.parse_args(argv)
    load_paper_env()
    cfg = Config.environment()
    api = Alpaca(os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID"),
                 os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY"))
    with SingleInstance(args.db.with_suffix(".lock")):
        ledger = Ledger(args.db)
        service = PaperService(api, ledger, cfg)
        try:
            while True:
                result = "error"
                try:
                    result = service.step()
                    service.state.meta("paper_heartbeat", utc_now().isoformat())
                    service.state.meta("paper_health", result)
                    print(json.dumps({"at": utc_now().isoformat(), "paper": result}), flush=True)
                    # Capture fills/fees/expiry/assignment to the exact-order audit.
                    interval = 3600 if result in {"closed", "outside_regular_hours"} else 300
                    if not hasattr(service, "last_activity_poll") or (utc_now() - service.last_activity_poll).total_seconds() >= interval:
                        collect_paper_activities(ledger)
                        service.last_activity_poll = utc_now()
                except Exception as exc:
                    service.state.meta("paper_health", "error:" + type(exc).__name__)
                    service.alert(f"paper service halted cycle: {type(exc).__name__}: {exc}")
                    if args.once:
                        raise
                if args.once:
                    break
                time.sleep(max(cfg.poll_seconds, 60) if result in {"closed", "outside_regular_hours"}
                           else cfg.poll_seconds)
        finally:
            ledger.close()


if __name__ == "__main__":
    main()
