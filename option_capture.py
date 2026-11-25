"""Independent, GET-only SPY option-chain evidence collector for paper research.

Archives both directions and nearby strikes at the first ORB, then follows
the frozen contract set through the 15:45 ET paper exit boundary. No order API.
Also records the same-day-expiry (0-DTE) ATM straddle pair at the break so the
short-premium study's modeled premium can be compared with real quotes.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

from forward_capture import Ledger, load_paper_env, stamp, utc_now
from nn_forecast import DEFAULT_MODEL, NeuralForecast
from paper_service import (DATA, ET, OCC, PAPER, SingleInstance, finite,
                           neural_target_plan, opening_signal)

ALLOWED = {(DATA, "/v2/stocks/bars"), (DATA, "/v2/stocks/SPY/quotes/latest"),
           (DATA, "/v1beta1/options/snapshots"), (PAPER, "/v2/options/contracts")}


@dataclass(frozen=True)
class CaptureConfig:
    stock_feed: str = "iex"
    option_feed: str = "indicative"
    poll_seconds: int = 15
    max_quote_age: int = 30
    strikes_per_right: int = 3
    expiries: int = 2

    @classmethod
    def environment(cls):
        config = cls(stock_feed=os.getenv("PAPER_STOCK_FEED", "iex"),
                     option_feed=os.getenv("PAPER_OPTION_FEED", "indicative"),
                     poll_seconds=int(os.getenv("CAPTURE_POLL_SECONDS", "15")),
                     max_quote_age=int(os.getenv("CAPTURE_MAX_QUOTE_AGE_SECONDS", "30")),
                     strikes_per_right=int(os.getenv("CAPTURE_STRIKES_PER_RIGHT", "3")),
                     expiries=int(os.getenv("CAPTURE_EXPIRIES", "2")))
        if (config.stock_feed not in {"iex", "sip"} or
                config.option_feed not in {"indicative", "opra"} or
                not 5 <= config.poll_seconds <= 120 or
                not 1 <= config.max_quote_age <= 900 or
                not 1 <= config.strikes_per_right <= 5 or
                not 1 <= config.expiries <= 3):
            raise ValueError("invalid capture feed/rate/universe configuration")
        return config


class ReadOnlyAlpaca:
    def __init__(self, key, secret, transport=None):
        if not key or not secret:
            raise ValueError("paper Alpaca key and secret required for market data")
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                        "Accept": "application/json"}
        self.transport = transport

    def get(self, host, path, params):
        if (host, path) not in ALLOWED:
            raise ValueError("collector GET path not allowlisted")
        url = host + path + "?" + urllib.parse.urlencode(params)
        if self.transport:
            return self.transport("GET", url, None, False)
        req = urllib.request.Request(url, headers=self.headers, method="GET")
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)


def quality(quote, now, age):
    if not isinstance(quote, dict):
        return "missing", None, None
    bid, ask = finite(quote.get("bp")), finite(quote.get("ap"))
    if not quote.get("t"):
        return "missing_timestamp", None, None
    try:
        source = datetime.fromisoformat(stamp(quote["t"]))
    except (TypeError, ValueError):
        return "invalid_timestamp", None, None
    lag = (now - source).total_seconds()
    source_at = source.isoformat() if lag >= 0 else None
    if lag < -2:
        return "future_quote", source_at, lag
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return "invalid_market", source_at, lag
    if lag > age:
        return "stale", source_at, lag
    return "fresh", source_at, lag


def select_universe(items, spot, day, config):
    """Frozen nearest strikes on both sides and up to two nearest expiries."""
    groups = {}
    for c in items:
        symbol = c.get("symbol", "")
        strike = finite(c.get("strike_price"))
        expiry = c.get("expiration_date")
        right = c.get("type")
        if (not OCC.fullmatch(symbol) or c.get("underlying_symbol") != "SPY" or
                right not in {"call", "put"} or symbol[9] != ("C" if right == "call" else "P") or
                c.get("status") != "active" or c.get("tradable") is not True or
                finite(c.get("multiplier")) != 100 or strike is None or
                not spot - 5 <= strike <= spot + 5 or
                not isinstance(expiry, str) or
                not (day + timedelta(days=1)).isoformat() <= expiry <=
                (day + timedelta(days=7)).isoformat()):
            continue
        groups.setdefault((expiry, right), []).append({"symbol": symbol, "type": right,
             "expiration_date": expiry, "strike_price": strike, "multiplier": 100})
    expiries = sorted({expiry for expiry, _ in groups})[:config.expiries]
    chosen = []
    for expiry in expiries:
        for right in ("call", "put"):
            chosen.extend(sorted(groups.get((expiry, right), []),
                                 key=lambda x: (abs(x["strike_price"] - spot), x["symbol"]))
                          [:config.strikes_per_right])
    if not chosen or not any(c["type"] == "call" for c in chosen) or not any(
            c["type"] == "put" for c in chosen):
        raise ValueError("both SPY option directions required to freeze universe")
    return chosen


def select_straddle(items, spot, day):
    """Same-day-expiry (0-DTE) ATM call and put nearest the capture spot.

    Research-only evidence for the short-premium study: real premium versus
    the Bachelier model. Empty when no tradable 0-DTE pair is listed.
    """
    best = {}
    for c in items:
        symbol = c.get("symbol", "")
        strike = finite(c.get("strike_price"))
        right = c.get("type")
        if (not OCC.fullmatch(symbol) or c.get("underlying_symbol") != "SPY" or
                right not in {"call", "put"} or
                symbol[9] != ("C" if right == "call" else "P") or
                c.get("status") != "active" or c.get("tradable") is not True or
                finite(c.get("multiplier")) != 100 or strike is None or
                c.get("expiration_date") != day.isoformat()):
            continue
        key = (abs(strike - spot), symbol)
        if right not in best or key < best[right][0]:
            best[right] = (key, {"symbol": symbol, "type": right,
                                 "expiration_date": day.isoformat(),
                                 "strike_price": strike, "multiplier": 100})
    if set(best) != {"call", "put"}:
        return []
    return [best["call"][1], best["put"][1]]


class Capture:
    def __init__(self, api, ledger, config, *, clock=utc_now, neural=None):
        self.api, self.ledger, self.config, self.clock = api, ledger, config, clock
        self.neural = neural
        self.db = ledger.db
        self.db.execute("CREATE TABLE IF NOT EXISTS option_capture_plans ("
                        "candidate_id TEXT PRIMARY KEY, signal_at TEXT NOT NULL, "
                        "deadline TEXT NOT NULL, plan_json TEXT NOT NULL, "
                        "created_at TEXT NOT NULL, finished_at TEXT)")
        self.db.commit()

    def event(self, kind, payload, candidate, now, *, event_id=None, source_at=None):
        self.ledger.append("scanner", kind, payload, candidate_id=candidate,
                           observed_at=now.isoformat(), source_at=source_at,
                           source="alpaca_" + self.config.option_feed, event_id=event_id)

    def get_plan(self, candidate):
        row = self.db.execute("SELECT plan_json,finished_at FROM option_capture_plans WHERE "
                              "candidate_id=?", (candidate,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else (None, None)

    def expire_prior(self, now):
        for candidate, plan_json in self.db.execute(
                "SELECT candidate_id,plan_json FROM option_capture_plans "
                "WHERE finished_at IS NULL AND deadline<?", (stamp(now.isoformat()),)):
            plan = json.loads(plan_json)
            if now.astimezone(ET).date().isoformat() == candidate.split(":")[1]:
                continue  # Today's deadline is finalized after its last poll.
            self.event("capture_incomplete", {"reason": "process missed capture deadline",
                "signal_at": plan["signal_at"], "deadline": plan["deadline"]},
                candidate, now, event_id="capture_incomplete:" + candidate)
            self.db.execute("UPDATE option_capture_plans SET finished_at=? WHERE candidate_id=?",
                            (stamp(now.isoformat()), candidate))
        self.db.commit()

    def bars(self, now, day):
        start = datetime.combine(day, dtime(9, 30), ET).astimezone(timezone.utc)
        response = self.api.get(DATA, "/v2/stocks/bars", {"symbols": "SPY",
            "timeframe": "1Min", "start": start.isoformat(),
            "end": (now - timedelta(minutes=1)).isoformat(),
            "feed": self.config.stock_feed, "limit": 500})
        if response.get("next_page_token"):
            raise ValueError("SPY bar response truncated")
        bars = response.get("bars", {}).get("SPY")
        if not isinstance(bars, list):
            raise ValueError("SPY bars missing")
        return bars

    def stock_quote(self, now, candidate, slot):
        response = self.api.get(DATA, "/v2/stocks/SPY/quotes/latest",
                                {"feed": self.config.stock_feed})
        quote = response.get("quote")
        state, source, lag = quality(quote, now, self.config.max_quote_age)
        self.event("spy_quote", {"quote": quote, "quality": state, "lag_seconds": lag,
                   "feed": self.config.stock_feed}, candidate, now,
                   event_id=f"capture_spy:{candidate}:{slot}", source_at=source)
        if state != "fresh":
            raise ValueError("SPY quote " + state)
        return (float(quote["bp"]) + float(quote["ap"])) / 2

    def contracts(self, day, spot):
        """Raw listed contracts from today (0-DTE straddle) out to day+7."""
        params = {"underlying_symbols": "SPY", "status": "active",
                  "expiration_date_gte": day.isoformat(),
                  "expiration_date_lte": (day + timedelta(days=7)).isoformat(),
                  "strike_price_gte": f"{spot-5:.2f}",
                  "strike_price_lte": f"{spot+5:.2f}", "limit": 1000}
        items = []
        for _ in range(5):
            response = self.api.get(PAPER, "/v2/options/contracts", params)
            items.extend(response.get("option_contracts", []))
            token = response.get("next_page_token")
            if not token:
                return items
            params["page_token"] = token
        raise ValueError("option contract pagination incomplete")

    def snapshots(self, symbols):
        params = {"symbols": ",".join(symbols), "feed": self.config.option_feed,
                  "limit": 100}
        found = {}
        for _ in range(3):
            response = self.api.get(DATA, "/v1beta1/options/snapshots", params)
            batch = response.get("snapshots")
            if not isinstance(batch, dict) or set(batch) - set(symbols) or set(batch) & set(found):
                raise ValueError("option snapshot response invalid or duplicated")
            found.update(batch)
            token = response.get("next_page_token")
            if not token:
                return found
            params["page_token"] = token
        raise ValueError("option snapshot pagination incomplete")

    def step(self):
        now = self.clock()
        day = now.astimezone(ET).date()
        candidate = f"SPY:{day}:orb"
        self.expire_prior(now)
        local = now.astimezone(ET).time()
        if local < dtime(9, 49) or local > dtime(15, 47):
            return "outside_capture_window"
        plan, finished = self.get_plan(candidate)
        if finished:
            row = self.db.execute("SELECT kind FROM evidence WHERE candidate_id=? AND "
                                  "kind IN ('capture_complete','capture_incomplete') "
                                  "ORDER BY observed_at DESC LIMIT 1", (candidate,)).fetchone()
            return row[0] if row else "capture_incomplete"
        slot = int(now.timestamp()) // self.config.poll_seconds
        if plan is None:
            try:
                bars = self.bars(now, day)
                signal = opening_signal(bars, now)
            except Exception as exc:
                self.event("capture_gap", {"stage": "signal", "reason": str(exc)},
                           candidate, now)
                return "signal_unavailable"
            if signal is None:
                return "waiting_for_breakout"
            deadline = datetime.fromisoformat(stamp(signal["signal_at"])) + timedelta(minutes=60)
            exit_until = datetime.combine(day, dtime(15, 45), ET).astimezone(timezone.utc)
            if now > deadline:
                self.event("capture_incomplete", {"reason": "breakout discovered after forecast window",
                           "signal": signal}, candidate, now,
                           event_id="capture_incomplete:" + candidate)
                return "missed_window"
            try:
                spot = self.stock_quote(now, candidate, slot)
                items = self.contracts(day, spot)
                universe = select_universe(items, spot, day, self.config)
            except Exception as exc:
                self.event("capture_gap", {"stage": "universe", "reason": str(exc)},
                           candidate, now)
                return "universe_unavailable"
            straddle = select_straddle(items, spot, day)
            if not straddle:
                self.event("capture_gap", {"stage": "straddle_universe",
                           "reason": "no tradable 0-DTE ATM call/put pair listed"},
                           candidate, now)
            forecast = None
            forecast_error = None
            if self.neural:
                try:
                    forecast = self.neural.predict(bars, now, signal["signal_at"])
                except Exception as exc:
                    forecast_error = f"{type(exc).__name__}: {exc}"
            plan = {"signal_at": signal["signal_at"], "deadline": deadline.isoformat(),
                    "exit_capture_until": exit_until.isoformat(),
                    "signal": signal, "spot_at_selection": spot,
                    "contracts": universe, "straddle_contracts": straddle,
                    "stock_feed": self.config.stock_feed,
                    "option_feed": self.config.option_feed, "forecast": forecast,
                    "forecast_error": forecast_error,
                    "neural_target_plan": (neural_target_plan(forecast, signal["signal_at"])
                                           if forecast else None)}
            self.db.execute("INSERT INTO option_capture_plans VALUES (?,?,?,?,?,NULL)",
                            (candidate, stamp(plan["signal_at"]), stamp(plan["deadline"]),
                             json.dumps(plan, sort_keys=True), stamp(now.isoformat())))
            self.db.commit()
            self.event("option_universe", plan, candidate, now,
                       event_id="capture_universe:" + candidate)
        exit_until = datetime.fromisoformat(stamp(plan.get("exit_capture_until", plan["deadline"])))
        if now > exit_until:
            last = self.db.execute("SELECT MAX(observed_at) FROM evidence WHERE candidate_id=? "
                                   "AND kind='option_chain_quote'", (candidate,)).fetchone()[0]
            kind = ("capture_complete" if last and
                    (exit_until - datetime.fromisoformat(last)).total_seconds() <=
                    self.config.poll_seconds + 5 else "capture_incomplete")
            self.event(kind, {"reason": "exit capture elapsed", "deadline": plan["deadline"],
                              "exit_capture_until": exit_until.isoformat(),
                              "last_observed_at": last}, candidate, now,
                       event_id=kind + ":" + candidate)
            self.db.execute("UPDATE option_capture_plans SET finished_at=? WHERE candidate_id=?",
                            (stamp(now.isoformat()), candidate))
            self.db.commit()
            return kind
        # The option call is independent of the stock call. Preserve each gap.
        try:
            self.stock_quote(now, candidate, slot)
        except Exception as exc:
            self.event("capture_gap", {"stage": "stock_quote", "reason": str(exc)},
                       candidate, now)
        straddle = plan.get("straddle_contracts") or []
        symbols = [c["symbol"] for c in plan["contracts"] + straddle]
        try:
            snapshots = self.snapshots(symbols)
        except Exception as exc:
            self.event("capture_gap", {"stage": "option_snapshots", "reason": str(exc)},
                       candidate, now)
            return "option_snapshot_unavailable"
        for contract in plan["contracts"]:
            symbol = contract["symbol"]
            snapshot = snapshots.get(symbol)
            quote = snapshot.get("latestQuote") if isinstance(snapshot, dict) else None
            state, source, lag = quality(quote, now, self.config.max_quote_age)
            self.event("option_chain_quote", {"contract": contract, "snapshot": snapshot,
                "quality": state, "lag_seconds": lag, "feed": self.config.option_feed,
                "signal_at": plan["signal_at"], "deadline": plan["deadline"]},
                candidate, now, event_id=f"capture_option:{candidate}:{slot}:{symbol}:{self.config.option_feed}",
                source_at=source)
        for contract in straddle:
            symbol = contract["symbol"]
            snapshot = snapshots.get(symbol)
            quote = snapshot.get("latestQuote") if isinstance(snapshot, dict) else None
            state, source, lag = quality(quote, now, self.config.max_quote_age)
            self.event("straddle_quote", {"contract": contract, "snapshot": snapshot,
                "quality": state, "lag_seconds": lag, "feed": self.config.option_feed,
                "signal_at": plan["signal_at"],
                "spot_at_selection": plan.get("spot_at_selection")},
                candidate, now, event_id=f"capture_straddle:{candidate}:{slot}:{symbol}:{self.config.option_feed}",
                source_at=source)
        if now >= exit_until:
            self.event("capture_complete", {"deadline": plan["deadline"],
                       "exit_capture_until": exit_until.isoformat()}, candidate, now,
                       event_id="capture_complete:" + candidate)
            self.db.execute("UPDATE option_capture_plans SET finished_at=? WHERE candidate_id=?",
                            (stamp(now.isoformat()), candidate))
            self.db.commit()
        return "snapshot_recorded"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    load_paper_env()
    if os.getenv("ALPACA_PAPER_ENDPOINT", PAPER).rstrip("/") != PAPER:
        raise ValueError("capture requires the paper Alpaca endpoint")
    cfg = CaptureConfig.environment()
    api = ReadOnlyAlpaca(os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID"),
                         os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY"))
    with SingleInstance(args.db.with_suffix(".lock")):
        ledger = Ledger(args.db)
        try:
            try:
                neural = NeuralForecast(Path(os.getenv("PAPER_NN_MODEL", str(DEFAULT_MODEL))))
            except (OSError, ValueError, KeyError) as exc:
                # Quote capture must continue when an optional forecast artifact
                # is absent or invalid; its absence is visible in the ledger.
                neural = None
                ledger.append("alerts", "capture_forecast_unavailable",
                              {"reason": str(exc)}, source="option_capture")
            capture = Capture(api, ledger, cfg, neural=neural)
            while True:
                state = "error"
                try:
                    state = capture.step()
                    ledger.db.execute("INSERT INTO meta(key,value) VALUES ('capture_heartbeat',?) "
                                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                      (utc_now().isoformat(),))
                    ledger.db.execute("INSERT INTO meta(key,value) VALUES ('capture_health',?) "
                                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (state,))
                    ledger.db.commit()
                    print(json.dumps({"at": utc_now().isoformat(), "capture": state}), flush=True)
                except Exception as exc:
                    ledger.db.execute("INSERT INTO meta(key,value) VALUES ('capture_health',?) "
                                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                      ("error:" + type(exc).__name__,))
                    ledger.db.commit()
                    ledger.append("alerts", "capture_error",
                                  {"error_type": type(exc).__name__, "reason": str(exc)},
                                  source="option_capture")
                    if args.once:
                        raise
                if args.once:
                    break
                time.sleep(60 if state in ("outside_capture_window", "capture_complete")
                           else cfg.poll_seconds)
        finally:
            ledger.close()


if __name__ == "__main__":
    main()
