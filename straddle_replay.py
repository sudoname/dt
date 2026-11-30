"""Read-only replay of the collector's two-leg, same-strike 0-DTE quotes."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
import math
from statistics import mean

from spy_orb import ET
from short_premium_study import leg_value, premium_event

AGE = timedelta(seconds=30)
ENTRY_WINDOW = timedelta(seconds=60)


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("quote timestamps must specify time zone")
    return stamp.astimezone(ET)


def legs(plan, day):
    contracts = plan.get("straddle_contracts") or []
    if len(contracts) != 2:
        return None
    by_right = {}
    for c in contracts:
        right = c.get("type")
        if (right not in ("call", "put") or c.get("expiration_date") != day
                or c.get("multiplier") != 100):
            return None
        strike = float(c["strike_price"])
        if not math.isfinite(strike) or strike <= 0:
            return None
        occ = "SPY" + day.replace("-", "")[2:] + right[0].upper() + f"{round(strike * 1000):08d}"
        if occ != c.get("symbol"):
            return None
        by_right[right] = (occ, strike)
    if set(by_right) != {"call", "put"} or by_right["call"][1] != by_right["put"][1]:
        return None
    return {v[0] for v in by_right.values()}, by_right["call"][1]


def ticks(events, symbols, signal, feed):
    by_poll = defaultdict(dict)
    for e in events:
        p = e["payload"]
        sym = p.get("contract", {}).get("symbol")
        if sym not in symbols or p.get("feed") != feed or p.get("quality") != "fresh":
            continue
        q = (p.get("snapshot") or {}).get("latestQuote") or {}
        try:
            seen, source = instant(e["observed_at"]), instant(q["t"])
            if instant(p["signal_at"]) != signal or not signal <= source <= seen <= source + AGE:
                continue
            bid, ask = float(q["bp"]), float(q["ap"])
        except (ValueError, TypeError, KeyError):
            continue
        if math.isfinite(ask) and 0 < bid <= ask:
            by_poll[seen][sym] = (bid, ask, source)
    return sorted((seen, pair) for seen, pair in by_poll.items() if set(pair) == symbols)


def normal_straddle(sigma, distance):
    return distance + 2 * leg_value(sigma, distance)


def implied_variance(credit, distance):
    """Normal-model total variance in bps squared implied by executable bids."""
    if credit < distance:
        return None
    low, high = 0.0, max(1.0, credit * 2)
    for _ in range(60):
        mid = (low + high) / 2
        if normal_straddle(mid, distance) < credit:
            low = mid
        else:
            high = mid
    return ((low + high) / 2) ** 2


def price_day(day, plan_event, events, bar_event, feed, spread_pct):
    plan = plan_event["payload"]
    identity = legs(plan, day)
    if not identity:
        return {"status": "no_same_strike_0dte_pair"}
    signal = instant(plan["signal_at"])
    spot = float(plan["spot_at_selection"])
    if not math.isfinite(spot) or spot <= 0 or signal.date().isoformat() != day:
        return {"status": "invalid_plan"}
    if plan.get("option_feed") != feed:
        return {"status": "feed_mismatch"}
    close = datetime.combine(signal.date(), time(16), ET)
    symbols, strike = identity
    pairs = ticks(events, symbols, signal, feed)
    entry = next((pair for seen, pair in pairs if instant(plan_event["observed_at"]) <= seen
                  and signal <= seen <= signal + ENTRY_WINDOW), None)
    if entry is None:
        return {"status": "missing_entry_quotes"}
    credit = sum(q[0] for q in entry.values())
    row = {"status": "missing_close_quotes", "entry_bid_credit_usd_per_share": credit,
           "entry_mid_credit_usd_per_share": sum((q[0] + q[1]) / 2 for q in entry.values())}
    factor = 10000 / spot
    distance = abs(strike - spot) * factor
    if bar_event:
        start = datetime.combine(signal.date(), time(9, 30), ET)
        if start + timedelta(minutes=bar_event["end"] + 1) != signal:
            bar_event = None
    info = premium_event(bar_event) if bar_event else None
    if info:
        model = normal_straddle(info["sigma_bps"], distance)
        intrinsic = abs(bar_event["bars"][-1]["c"] - strike) * factor
        row["modeled_entry_premium_bps"] = model
        row["bid_minus_model_entry_bps"] = credit * factor - model
        row["modeled_same_straddle_net_bps"] = model - intrinsic - spread_pct * (model + intrinsic)
        ivar = implied_variance(credit * factor, distance)
        # Use captured spot as the initial observation, then post-signal closes.
        path = [spot] + [b["c"] for b in bar_event["bars"][bar_event["end"] + 1:]]
        realized = sum((10000 * math.log(b / a)) ** 2 for a, b in zip(path, path[1:]))
        row["bid_implied_normal_variance_minus_realized_bps2"] = (
            ivar - realized if ivar is not None else None)
    closing = next((pair for seen, pair in reversed(pairs) if seen <= close
                    and all(close - AGE <= q[2] <= close for q in pair.values())), None)
    if closing is None:
        return row
    debit = sum(q[1] for q in closing.values())
    mid_exit = sum((q[0] + q[1]) / 2 for q in closing.values())
    row.update(status="priced", close_ask_debit_usd_per_share=debit,
               observed_spread_cost_bps=(row["entry_mid_credit_usd_per_share"] - credit +
                                          debit - mid_exit) * factor,
               quote_net_bps=(credit - debit) * factor,
               quote_net_usd_per_one_straddle=100 * (credit - debit))
    return row


def comparison(events, historical, feed, spread_pct, chosen_policy):
    plans, quotes = defaultdict(list), defaultdict(list)
    for e in events:
        if e["kind"] == "option_universe":
            day = instant(e["payload"]["signal_at"]).date().isoformat()
            if e["candidate_id"] == f"SPY:{day}:orb":
                plans[day].append(e)
        elif e["kind"] == "straddle_quote":
            quotes[e["candidate_id"]].append(e)
    by_day = {e["day"]: e for e in historical}
    rows = {}
    for day in sorted(plans):
        if len(plans[day]) != 1:
            rows[day] = {"status": "ambiguous_plan"}
            continue
        e = plans[day][0]
        rows[day] = price_day(day, e, quotes[e["candidate_id"]], by_day.get(day), feed, spread_pct)
    groups = defaultdict(list)
    for day in sorted(set(by_day) | set(rows)):
        cohort = "train" if day < "2025" else "validation" if day < "2026" else "holdout"
        groups[cohort].append(rows.get(day, {"status": "no_capture"}))
    cohorts = {}
    for name, opportunities in groups.items():
        priced = [r for r in opportunities if r["status"] == "priced"]
        paired = [r for r in priced if "modeled_same_straddle_net_bps" in r]
        cohorts[name] = {"opportunities": len(opportunities),
                         "coverage": dict(Counter(r["status"] for r in opportunities)),
                         "quote_priced_sessions": len(priced), "paired_sessions": len(paired),
                         "observed_quote_mean_bps_on_priced": mean(r["quote_net_bps"] for r in priced) if priced else None,
                         "paired_quote_mean_bps": mean(r["quote_net_bps"] for r in paired) if paired else None,
                         "paired_model_mean_bps": mean(r["modeled_same_straddle_net_bps"] for r in paired) if paired else None,
                         "original_winged_model_mean_bps": chosen_policy[name]["mean_bps"] if chosen_policy else None}
    return {"instrument": "One short ATM call and one short put at the same captured strike, no wings",
            "feed": feed, "entry": "first synchronized fresh pair within 60s of break, sell both bids",
            "settlement": "quote closeout at both asks observed in final 30s through 16:00 ET on full sessions; before commissions, no broker fills",
            "limitations": "The standard collector stops at 15:45 ET and captures no protective wings. Missing observations are unresolved. The variance diagnostic uses a normal-model inversion of the observed bid credit and post-break squared log returns.",
            "status": "quote observations available" if any(r["status"] == "priced" for r in rows.values()) else "insufficient data",
            "cohorts": cohorts, "captured_sessions": rows}
