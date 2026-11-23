"""Research-only quote-aware SPY option selector and evidence coverage report.

Delta/gamma/theta are a point-scenario approximation, not an option price
forecast or executable EV. Never submits or promotes an order.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from forward_capture import Ledger
from option_replay import replay
from paper_service import finite, neural_target_plan


def score(contract, snapshot, forecast, spot, *, fee_dollars=1.0,
          exit_slippage=0.02, entry_buffer=0.02, max_premium=200.0,
          max_spread_ratio=.20):
    """Conservative point-target proxy, with explicit untradeable reasons."""
    symbol = contract["symbol"]
    quote = (snapshot or {}).get("latestQuote") or {}
    greeks = (snapshot or {}).get("greeks") or {}
    bid, ask = finite(quote.get("bp")), finite(quote.get("ap"))
    delta, gamma, theta = (finite(greeks.get(k)) for k in
                           ("delta", "gamma", "theta"))
    iv = finite((snapshot or {}).get("impliedVolatility"))
    target = finite(forecast.get("predicted_spy_price"))
    result = {"symbol": symbol, "strike_price": contract["strike_price"],
              "expiration_date": contract["expiration_date"], "type": contract["type"],
              "entry_bid": bid, "entry_ask": ask, "delta": delta, "gamma": gamma,
              "theta": theta, "iv": iv, "model_net_dollars": None}
    if (bid is None or ask is None or bid <= 0 or ask < bid or
            delta is None or gamma is None or theta is None or iv is None or iv <= 0
            or target is None or spot <= 0 or not 0 < abs(delta) <= 1 or gamma < 0):
        return {**result, "status": "unresolved_missing_quote_or_greeks"}
    if (contract["type"] == "call" and delta <= 0 or
            contract["type"] == "put" and delta >= 0):
        return {**result, "status": "invalid_delta_direction"}
    if (ask - bid) / ask > max_spread_ratio:
        return {**result, "status": "spread_blocked"}
    entry_limit = round(ask + min(entry_buffer, ask * .05) + 1e-9, 2)
    if entry_limit * 100 > max_premium:
        return {**result, "status": "premium_blocked", "entry_limit": entry_limit}
    move = target - spot
    # Theta is quoted per day; 60/390 trading minutes is a deliberately
    # adverse time-decay proxy for this one-hour scenario, not a pricing model.
    projected_bid = max(0.0, bid + delta * move +
                        .5 * gamma * move * move + theta * (60 / 390) -
                        exit_slippage)
    modeled_net = 100 * (projected_bid - entry_limit) - fee_dollars
    required_move = (entry_limit - bid + exit_slippage + fee_dollars / 100 -
                     theta * (60 / 390)) / abs(delta)
    return {**result, "status": "point_scenario_positive" if modeled_net > 0 else
            "point_scenario_nonpositive", "entry_limit": entry_limit,
            "projected_exit_bid": round(projected_bid, 4),
            "model_net_dollars": round(modeled_net, 2),
            "approx_required_spy_move_dollars": round(required_move, 4),
            "fees_assumed_dollars": fee_dollars, "exit_slippage_assumed": exit_slippage,
            "theta_fraction_of_day": 60 / 390}


def contiguous(ticks, start, end, max_gap_seconds):
    """Require fresh quotes across the entire interval, including both edges."""
    times = sorted({datetime.fromisoformat(t["observed_at"]) for t in ticks
                    if t["payload"].get("quality") == "fresh" and
                    start <= datetime.fromisoformat(t["observed_at"]) <= end})
    return bool(times and (times[0] - start).total_seconds() <= max_gap_seconds and
                (end - times[-1]).total_seconds() <= max_gap_seconds and
                all((b - a).total_seconds() <= max_gap_seconds for a, b in
                    zip(times, times[1:])))


def summarize(rows, plans, *, poll_seconds=15):
    by_candidate = defaultdict(list)
    for row in rows:
        if row["component"] == "scanner":
            by_candidate[row["candidate_id"]].append(row)
    result = []
    for candidate, plan, created, finished in plans:
        events = by_candidate[candidate]
        deadline = datetime.fromisoformat(plan["deadline"])
        exit_until = datetime.fromisoformat(plan.get("exit_capture_until", plan["deadline"]))
        start = datetime.fromisoformat(created)
        quotes = defaultdict(list)
        for event in events:
            if event["kind"] == "option_chain_quote":
                quotes[event["payload"]["contract"]["symbol"]].append(event)
        coverage = []
        entry = {}
        max_gap = 2 * poll_seconds + 5
        for contract in plan["contracts"]:
            symbol = contract["symbol"]
            ticks = quotes[symbol]
            fresh = [q for q in ticks if q["payload"]["quality"] == "fresh" and
                     isinstance(q["payload"].get("snapshot"), dict)]
            first = next((q for q in fresh if datetime.fromisoformat(q["observed_at"]) <=
                          start + timedelta(seconds=poll_seconds + 5)), None)
            last = next((q for q in reversed(fresh) if datetime.fromisoformat(q["observed_at"]) <=
                         deadline and (deadline - datetime.fromisoformat(q["observed_at"]))
                         .total_seconds() <= poll_seconds + 5), None)
            if first:
                entry[symbol] = first["payload"]["snapshot"]
            horizon_complete = contiguous(fresh, start, deadline, max_gap)
            exit_path_complete = contiguous(fresh, start, exit_until, max_gap)
            mark = (round(100 * (float(last["payload"]["snapshot"]["latestQuote"]["bp"]) -
                                 float(first["payload"]["snapshot"]["latestQuote"]["ap"])), 2)
                    if first and last and horizon_complete else None)
            coverage.append({"symbol": symbol, "snapshots": len(ticks), "fresh": len(fresh),
                "missing_or_stale": len(ticks) - len(fresh),
                "horizon_complete": horizon_complete,
                "exit_path_complete": exit_path_complete,
                "maximum_allowed_gap_seconds": max_gap,
                "first_at": first["observed_at"] if first else None,
                "last_at": last["observed_at"] if last else None,
                "state": "mark_derived_fee_unknown" if mark is not None else "unresolved",
                "gross_ask_to_bid_mark_dollars": mark,
                "note": "No demonstrated entry/exit fill; gross scenario excludes fees"})
        forecast = plan.get("forecast")
        target = (neural_target_plan(forecast, plan["signal_at"])
                  if isinstance(forecast, dict) else {"direction": "abstain"})
        spot = finite(plan.get("spot_at_selection")) or 0
        direction = target["direction"]
        remaining_bps = (10000 * math.log(target["target_spy_price"] / spot)
                         if direction != "abstain" and spot > 0 else None)
        rankings = []
        if (direction != "abstain" and not plan["signal"].get("late") and
                remaining_bps is not None and
                (remaining_bps >= 10 if direction == "call" else remaining_bps <= -10)):
            for contract in plan["contracts"]:
                if contract["type"] != direction:
                    continue
                snapshot = entry.get(contract["symbol"])
                rankings.append(score(contract, snapshot, forecast, spot))
        eligible = [r for r in rankings if r["status"] == "point_scenario_positive"]
        nearest = min((r for r in rankings if r["status"] not in
                       {"unresolved_missing_quote_or_greeks", "invalid_delta_direction"}),
                      key=lambda r: (r["expiration_date"], abs(r["strike_price"] - spot),
                                     r["symbol"]), default=None)
        ranked = max(eligible, key=lambda r: (r["model_net_dollars"], -abs(
                     r["strike_price"] - spot)), default=None)
        gross_marks = {c["symbol"]: c["gross_ask_to_bid_mark_dollars"]
                       for c in coverage if c["state"] == "mark_derived_fee_unknown"}
        atm_symbol = nearest["symbol"] if nearest else None
        shadow_symbol = ranked["symbol"] if ranked else None
        # These are descriptive bid marks only. No quote mark is substituted
        # for an entry/exit fill in the forward promotion comparison.
        marked_pair = (gross_marks[shadow_symbol] - gross_marks[atm_symbol]
                       if shadow_symbol in gross_marks and atm_symbol in gross_marks
                       else None)
        baseline_contracts = [c for c in plan["contracts"]
                              if c["type"] == plan["signal"]["direction"]]
        baseline_symbol = min(baseline_contracts, key=lambda c: (
            c["expiration_date"], abs(c["strike_price"] - spot), c["symbol"]))["symbol"] if baseline_contracts else None
        def path_for(symbol, strategy):
            if symbol is None:
                return {"state": "abstain", "reason": "no_selected_contract",
                        "modeled_after_assumed_cost_dollars": 0.0}
            return replay(events, symbol, created_at=created,
                          exit_until=plan.get("exit_capture_until", plan["deadline"]),
                          strategy=strategy,
                          target_spy_price=target.get("target_spy_price") if strategy == "neural" else None,
                          forecast_deadline=plan["deadline"] if strategy == "neural" else None,
                          poll_seconds=poll_seconds)
        path_replay = {"orb_atm": path_for(baseline_symbol, "baseline"),
                       "neural_atm": path_for(atm_symbol, "neural"),
                       "neural_shadow": path_for(shadow_symbol, "neural")}
        result.append({"candidate_id": candidate, "signal_at": plan["signal_at"],
            "deadline": plan["deadline"], "finished_at": finished,
            "capture_state": ("complete" if any(e["kind"] == "capture_complete" for e in events)
                              else "incomplete"), "feed": plan["option_feed"],
            "contract_coverage": coverage, "model_direction": direction,
            "remaining_target_bps_at_selection": remaining_bps,
            "shadow_candidates": rankings,
            "current_atm_reference": atm_symbol,
            "orb_atm_reference": baseline_symbol,
            "shadow_selected": shadow_symbol,
            "quote_path_replay": path_replay,
            "gross_mark_comparison_fee_unknown": {
                "current_atm": gross_marks.get(atm_symbol),
                "shadow_selected": gross_marks.get(shadow_symbol),
                "shadow_minus_atm": round(marked_pair, 2) if marked_pair is not None else None},
            "shadow_status": "modeled_positive_research_only" if ranked else
                             "abstain_or_no_modeled_positive_option"})
    counts = Counter(c["state"] for session in result for c in session["contract_coverage"])
    return {"sessions": result, "counts": dict(counts),
            "capture_sessions": len(result),
            "note": "Separate mark-derived, unresolved, and broker fill-backed outcomes. "
                    "Point scenario uses delta/gamma/theta, assumed fees/slippage and "
                    "observed entry quotes; it is not expected value, an executable "
                    "option price, or a promotion signal. Replayed limit crossings and "
                    "bid exits are assumptions, not broker fills."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/option_evidence.sqlite"))
    parser.add_argument("--out", type=Path, default=Path("results/option_shadow_report.json"))
    args = parser.parse_args(argv)
    ledger = Ledger(args.db)
    try:
        try:
            cur = ledger.db.execute("SELECT candidate_id,plan_json,created_at,finished_at "
                                    "FROM option_capture_plans")
            plans = [(cid, json.loads(blob), created, finished)
                     for cid, blob, created, finished in cur]
        except Exception as exc:
            if "no such table" not in str(exc):
                raise
            plans = []
        report = summarize(list(ledger.rows()), plans)
    finally:
        ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"capture_sessions": report["capture_sessions"],
                      "counts": report["counts"]}))


if __name__ == "__main__":
    main()
