"""One fully funded research sleeve per rule. Adjusted OHLC includes distributions."""
from math import isfinite
from statistics import mean


def daily(rows, bps=5):
    """One split, including 252 warmup sessions and a final liquidation open.
    Rows are ordered (session, {ticker: (adjusted open, adjusted close)}).
    """
    if bps not in (5, 10) or len(rows) < 255:
        raise ValueError("cost or history")
    assets = sorted(("SPY", "GLD", "TLT"))
    prices = {a: [] for a in assets}
    for i, (day, book) in enumerate(rows):
        if i and day <= rows[i-1][0]:
            raise ValueError("session order")
        for a in assets:
            o, c = book[a]
            if not all(isfinite(x) and x > 0 for x in (o,c)):
                raise ValueError("bad price")
            prices[a].append(c)
    out = []
    prior = {}
    fee = bps / 10000
    for i in range(253, len(rows)-1):
        day, book = rows[i]
        following = rows[i+1][1]
        spy = prices["SPY"]
        mom = {a: p[i-1]/p[i-253]-1 for a,p in prices.items()}
        best = max(assets, key=mom.get)
        picks = {"trend-sma200": "SPY" if spy[i-1] > mean(spy[i-200:i]) else None,
                 "trend-mom252": "SPY" if mom["SPY"] > 0 else None,
                 "cross-asset": best if mom[best] > 0 else None, "buy_hold":"SPY"}
        record = {}
        for arm, asset in picks.items():
            prev = prior.get(arm)
            buy = int(asset is not None and asset != prev)
            sell = int(prev is not None and asset != prev) + int(bool(asset) and i == len(rows)-2)
            gross = following[asset][0]/book[asset][0] if asset else 1
            record[arm] = (gross*(1-fee)**sell/(1+fee)**buy-1, buy+sell, int(bool(asset)))
            prior[arm] = asset
        o,c = book["SPY"]
        for arm, ratio in [("intraday",c/o), ("overnight",following["SPY"][0]/c)]:
            record[arm] = (ratio*(1-fee)/(1+fee)-1, 2, 1)
        record["cash"] = (0.,0,0)
        out.append((day,record))
    return out


def research(rows, manifest, files):
    """Audit encoded input and code before evaluating independent splits."""
    import json
    from datetime import date
    from pathlib import Path
    from structural_validation import audit, partition, evaluate, PLAN
    for name in ("structural_daily.py","structural_validation.py","structural_registration.json"):
        if Path(files[name]).resolve() != Path(__file__).with_name(name).resolve():
            raise ValueError("code mismatch")
    audit(manifest,files)
    if rows != json.loads(Path(files["sessions"]).read_text(encoding="utf8")):
        raise ValueError("unfrozen rows")
    groups = partition([date.fromisoformat(day) for day,_ in rows])
    reports = {}
    for split,indices in groups.items():
        if len(indices)<2 or indices[0]<253 or (split=="holdout" and not manifest.get("release_holdout")):
            reports[split] = {a:dict(verdict="BLOCKED") for a in PLAN["arms"]}
            continue
        window = rows[indices[0]-253:indices[-1]+1]
        series = {a:[] for a in PLAN["arms"]}
        for (_,base),(_,stress) in zip(daily(window),daily(window,10)):
            for a in series:
                ref = "intraday" if a=="overnight" else "buy_hold"
                ret,turn,exposure = base[a]
                series[a].append([ret,base[ref][0],stress[a][0],stress[ref][0],
                                  turn,exposure,exposure])
        reports[split] = evaluate(series,split)
    return reports
