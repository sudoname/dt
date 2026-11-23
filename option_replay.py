"""Quote-path research replay. Marks and assumed fills are never broker fills."""
from __future__ import annotations

from datetime import datetime, timedelta

from paper_service import finite


def _quote(event):
    payload = event["payload"]
    return ((payload.get("snapshot") or {}).get("latestQuote") or {}
            if event["kind"] == "option_chain_quote" else payload.get("quote") or {})


def replay(events, symbol, *, created_at, exit_until, strategy,
           target_spy_price=None, forecast_deadline=None, poll_seconds=15,
           entry_order_age=90, entry_buffer=.02, max_premium=200,
           max_spread_ratio=.20, exit_slippage=.02, roundtrip_fee=1.0):
    """Conservative 1-contract limit-entry / bid-exit scenario on captured quotes.

    The next observed ask within 90 seconds is only a crossing proxy. Its
    presence does not establish queue priority, an actual fill, or live P&L.
    """
    start, end = datetime.fromisoformat(created_at), datetime.fromisoformat(exit_until)
    gap = 2 * poll_seconds + 5
    ticks = sorted((e for e in events if e["kind"] == "option_chain_quote" and
                    e["payload"]["contract"]["symbol"] == symbol and
                    e["payload"].get("quality") == "fresh" and
                    start <= datetime.fromisoformat(e["observed_at"]) <= end),
                   key=lambda x: x["observed_at"])
    if not ticks or (datetime.fromisoformat(ticks[0]["observed_at"]) - start).total_seconds() > gap:
        return {"state": "unresolved", "reason": "entry_quote_missing"}
    first, first_at = _quote(ticks[0]), datetime.fromisoformat(ticks[0]["observed_at"])
    bid, ask = finite(first.get("bp")), finite(first.get("ap"))
    if bid is None or ask is None or ask <= 0 or (ask - bid) / ask > max_spread_ratio:
        return {"state": "abstain", "reason": "entry_spread_blocked"}
    limit = round(ask + min(entry_buffer, ask * .05) + 1e-9, 2)
    if 100 * limit > max_premium:
        return {"state": "abstain", "reason": "entry_premium_blocked"}
    window_end = first_at + timedelta(seconds=entry_order_age)
    entry_ticks = [t for t in ticks[1:] if datetime.fromisoformat(t["observed_at"]) <= window_end]
    if (not entry_ticks or
            any((b - a).total_seconds() > gap for a, b in zip(
                [first_at] + [datetime.fromisoformat(t["observed_at"]) for t in entry_ticks[:-1]],
                [datetime.fromisoformat(t["observed_at"]) for t in entry_ticks])) or
            (window_end - datetime.fromisoformat(entry_ticks[-1]["observed_at"])).total_seconds() > gap):
        return {"state": "unresolved", "reason": "entry_path_gap", "entry_limit": limit}
    fill = next((t for t in entry_ticks if finite(_quote(t).get("ap")) is not None and
                 finite(_quote(t).get("ap")) <= limit), None)
    if fill is None:
        return {"state": "missed_limit", "entry_limit": limit,
                "modeled_after_assumed_cost_dollars": 0.0}
    filled_at = datetime.fromisoformat(fill["observed_at"])
    # No path-dependent conclusion may cross a large quote outage.
    path = [t for t in ticks if datetime.fromisoformat(t["observed_at"]) >= filled_at]
    stock = sorted((e for e in events if e["kind"] == "spy_quote" and
                    e["payload"].get("quality") == "fresh" and
                    filled_at <= datetime.fromisoformat(e["observed_at"]) <= end),
                   key=lambda e: e["observed_at"])
    stock_index, previous_stock = 0, filled_at
    peak = 0.0
    stop = .75 * limit
    previous = filled_at
    deadline = datetime.fromisoformat(forecast_deadline) if forecast_deadline else None
    for t in path:
        at = datetime.fromisoformat(t["observed_at"])
        if (at - previous).total_seconds() > gap:
            return {"state": "unresolved", "reason": "exit_option_quote_gap", "entry_limit": limit}
        previous = at
        bid = finite(_quote(t).get("bp"))
        if bid is None:
            return {"state": "unresolved", "reason": "exit_bid_missing", "entry_limit": limit}
        peak = max(peak, bid)
        if peak >= 1.10 * limit:
            trail = .10 if peak >= 1.20 * limit else .20
            stop = max(stop, peak * (1 - trail))
        reason = ("trailing_stop" if bid <= stop else
                  "take_profit" if bid >= 1.50 * limit else None)
        if strategy == "neural" and reason is None:
            while stock_index < len(stock) and stock[stock_index]["observed_at"] <= t["observed_at"]:
                s = stock[stock_index]
                when = datetime.fromisoformat(s["observed_at"])
                if (when - previous_stock).total_seconds() > gap:
                    return {"state": "unresolved", "reason": "exit_stock_quote_gap", "entry_limit": limit}
                previous_stock = when
                q = _quote(s)
                midpoint = (float(q["bp"]) + float(q["ap"])) / 2
                if target_spy_price and (midpoint >= target_spy_price if symbol[9] == "C"
                                         else midpoint <= target_spy_price):
                    reason = "spy_target"
                stock_index += 1
            if reason is None and deadline and at >= deadline:
                reason = "forecast_deadline"
            if reason is None and (at - previous_stock).total_seconds() > gap:
                return {"state": "unresolved", "reason": "exit_stock_quote_gap", "entry_limit": limit}
        if reason is None and t is path[-1] and (end - at).total_seconds() <= gap:
            reason = "end_of_day"
        if reason:
            exit_proxy = max(0.0, bid - exit_slippage)
            return {"state": "mark_derived_assumed_cost", "exit_reason": reason,
                    "entry_limit": limit, "entry_at": fill["observed_at"],
                    "exit_bid": bid, "exit_at": t["observed_at"],
                    "modeled_after_assumed_cost_dollars": round(
                        100 * (exit_proxy - limit) - roundtrip_fee, 2),
                    "assumptions": {"limit_fill_proxy": "next observed ask <= limit; worst entry at limit",
                                    "exit_slippage_per_contract": exit_slippage,
                                    "roundtrip_fee_dollars": roundtrip_fee}}
    return {"state": "unresolved", "reason": "exit_window_not_captured", "entry_limit": limit}
