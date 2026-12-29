"""Offline preregistered multi-asset Williams and trend proxy. Never trades."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
SPEC = ROOT / "studies/COMPLEMENTARY_STRATEGIES_SPEC.md"
PLAN = json.loads((ROOT / "complementary_registration.json").read_text())
ASSETS = tuple(PLAN["assets"])
ARMS = tuple(PLAN["arms"])
CAPITAL = 100_000.0
COSTS = tuple(PLAN["costs"])
SPLITS = {"train": (2008, 2021), "validation": (2022, 2026), "holdout": (2027, 2036)}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_evidence(directory):
    """Fail closed on absent/ambiguous evidence; reviewer verifies attestations."""
    directory = Path(directory)
    if digest(SPEC) != PLAN["protocol_sha256"]:
        raise ValueError("BLOCKED: frozen protocol hash mismatch")
    manifest = json.loads((directory / "manifest.json").read_text())
    for key in ("source", "adjustments", "calendar", "availability", "reviewer",
                "calendar_verified_through", "untouched_from"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f"BLOCKED: missing {key}")
    for key in ("adjusted", "complete_calendar", "independently_reviewed"):
        if manifest.get(key) is not True:
            raise ValueError(f"BLOCKED: {key} not attested")
    files = {"sessions.csv", "bars.csv"}
    if set(manifest.get("sha256", {})) != files:
        raise ValueError("BLOCKED: incomplete manifest")
    for f in files:
        if digest(directory / f) != manifest["sha256"][f]:
            raise ValueError(f"BLOCKED: hash mismatch {f}")
    with (directory / "sessions.csv").open(newline="") as f:
        days = [date.fromisoformat(r["date"]) for r in csv.DictReader(f)]
    verified = date.fromisoformat(manifest["calendar_verified_through"])
    if (not days or days != sorted(set(days)) or days[0] > date(2007, 1, 3)
            or days[-1] != verified or verified > date.today()
            or days[-1].year > 2036
            or sum(d.year < 2008 for d in days) < 253):
        raise ValueError("BLOCKED: invalid, incomplete or insufficient calendar")
    if date.fromisoformat(manifest["untouched_from"]) > date(2027, 1, 1):
        raise ValueError("BLOCKED: holdout was not independently reserved")
    # Date/asset keys must match the declared calendar exactly.
    dayidx = {d.isoformat(): i for i, d in enumerate(days)}
    assetidx = {a: i for i, a in enumerate(ASSETS)}
    bars = np.full((len(days), len(ASSETS), 4), np.nan)
    with (directory / "bars.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            if r["date"] not in dayidx or r["symbol"] not in assetidx:
                raise ValueError("BLOCKED: unexpected symbol or session")
            i, j = dayidx[r["date"]], assetidx[r["symbol"]]
            if not np.isnan(bars[i, j]).all():
                raise ValueError("BLOCKED: duplicate bar")
            o, h, l, c = (float(r[k]) for k in ("open", "high", "low", "close"))
            if not all(np.isfinite([o,h,l,c])) or not 0 < l <= min(o,c) <= max(o,c) <= h:
                raise ValueError("BLOCKED: invalid OHLC")
            bars[i,j] = o,h,l,c
    if not np.isfinite(bars).all():
        raise ValueError("BLOCKED: missing bars; never impute")
    return days, bars, manifest


def williams_value(prior, current):
    high = max(prior[1], current[1])
    low = min(prior[2], current[2])
    return -100 * (high-current[3]) / (high-low) if high > low else None


def next_signal(arm, days, bars, i, j, held):
    """Called at close; cannot consume next session price."""
    if arm == ARMS[0]:
        prior, cur = bars[i-1,j], bars[i,j]
        value = williams_value(prior, cur)
        if held:
            return not (cur[3] > prior[1] or (value is not None and value > -30))
        return value is not None and value < -90
    if arm == ARMS[1]:
        # Next session's DATE is known ex ante; its prices are never read.
        if days[i].month != days[i+1].month:
            return bool(bars[i,j,3] / bars[i-252,j,3] > 1)
        return held
    raise ValueError("unknown arm")


def replay(days, bars, start, end, arm, bps):
    """Replay inclusive split, liquidate on final open; independent sleeves."""
    if arm not in (*ARMS, "benchmark") or bps not in COSTS or start < 253 or end <= start:
        raise ValueError("invalid split, arm, or cost")
    n = len(ASSETS)
    initial = CAPITAL/n
    cash = np.full(n, initial)
    shares = np.zeros(n)
    wants = np.full(n, arm == "benchmark", dtype=bool)
    entry = [None]*n
    trades, daily = [], []
    fee, flat_fee = bps/10000, float(bps > 0)
    for i in range(start,end+1):
        turnover = 0.0
        for j, a in enumerate(ASSETS):
            op = float(bars[i,j,0])
            forced = i == end and shares[j] > 0 and wants[j]
            target = bool(wants[j]) and i != end
            if shares[j] and not target:
                value = shares[j]*op
                proceeds = value*(1-fee)-flat_fee
                cash[j] += proceeds
                turnover += value
                record = entry[j]
                trades.append(dict(symbol=a, entry_date=record[0], exit_date=days[i].isoformat(),
                    entry_budget=record[1], entry_price=record[2], exit_price=op,
                    pnl=float(proceeds-record[1]), forced=bool(forced)))
                shares[j] = 0
                entry[j] = None
            elif target and not shares[j] and cash[j] > flat_fee:
                budget = float(cash[j])
                shares[j] = (budget-flat_fee)/(op*(1+fee))
                cash[j] = 0
                turnover += shares[j]*op
                entry[j] = (days[i].isoformat(),budget,op)
        mark = shares*bars[i,:,3]+cash
        daily.append(dict(date=days[i].isoformat(), equity=float(mark.sum()),
                          exposure=float((shares*bars[i,:,3]).sum()/mark.sum()),
                          turnover=float(turnover), sleeve_equity=mark.tolist()))
        if i < end and arm != "benchmark":
            wants = np.array([next_signal(arm,days,bars,i,j,bool(shares[j])) for j in range(n)])
    return dict(daily=daily,trades=trades)


def returns(run):
    equity = [CAPITAL]+[r["equity"] for r in run["daily"]]
    return np.asarray(equity[1:])/np.asarray(equity[:-1])-1


def metrics(run):
    r = returns(run)
    equity = np.r_[CAPITAL,[x["equity"] for x in run["daily"]]]
    trades = run["trades"]
    natural = [x for x in trades if not x["forced"]]
    gain = sum(max(0,t["pnl"]) for t in natural)
    loss = -sum(min(0,t["pnl"]) for t in natural)
    return dict(
        sessions=len(r), ending_equity=float(equity[-1]), net_pnl=float(equity[-1]-CAPITAL),
        expectancy=float(r.mean()), annualized=float((equity[-1]/CAPITAL)**(252/len(r))-1),
        sharpe=float(r.mean()/r.std(ddof=1)*np.sqrt(252)) if len(r)>1 and r.std(ddof=1)>0 else None,
        max_drawdown=float(np.max(1-equity/np.maximum.accumulate(equity))),
        expected_shortfall=float(np.sort(r)[:max(1,int(np.ceil(.05*len(r))))].mean()),
        trade_pf=float(gain/loss) if loss else None, natural_trades=len(natural),
        forced_trades=len(trades)-len(natural),
        exposure=float(np.mean([x["exposure"] for x in run["daily"]])),
        turnover=float(sum(x["turnover"] for x in run["daily"])),
        per_symbol={a:dict(natural_trades=sum(t["symbol"]==a for t in natural),
            pnl=float(run["daily"][-1]["sleeve_equity"][j]-CAPITAL/len(ASSETS)))
            for j,a in enumerate(ASSETS)})


def inference(x, family):
    """Joint date-block resampling, centered one-sided tests, adjusted bound."""
    x = np.asarray(x,dtype=float)
    n,k = x.shape
    block, draws = PLAN["block"], PLAN["bootstrap_draws"]
    if n < block or not np.isfinite(x).all() or family < PLAN["family_floor"]:
        raise ValueError("invalid inference input")
    rng = np.random.default_rng(PLAN["seed"])
    samples = np.empty((draws,k))
    for i in range(0,draws,40):
        batch = min(40,draws-i)
        starts = rng.integers(0,n,(batch,(n+block-1)//block,1))
        idx = ((starts+np.arange(block))%n).reshape(batch,-1)[:,:n]
        samples[i:i+batch]=x[idx].mean(axis=1)
    observed=x.mean(axis=0)
    p=(1+((samples-observed)>=observed).sum(axis=0))/(draws+1)
    return [dict(excess=float(observed[j]),p=float(p[j]),m=family,
                 p_adj=min(1.,float(p[j]*family)),
                 lower=float(np.quantile(samples[:,j],.05/family)),
                 ci95=np.quantile(samples[:,j],[.025,.975]).tolist()) for j in range(k)]


def research(days,bars,manifest,family):
    if family < PLAN["family_floor"]:
        raise ValueError("family size below preregistered floor")
    results={}
    for split,(lo,hi) in SPLITS.items():
        ids=[i for i,d in enumerate(days) if lo<=d.year<=hi]
        if len(ids)<2 or ids[0]<253:
            results[split]={"status":"BLOCKED_MISSING_HISTORY"}
            continue
        series={}
        for cost in COSTS:
            runs={a:replay(days,bars,ids[0],ids[-1],a,cost) for a in (*ARMS,"benchmark")}
            series[str(cost)]={a:dict(**v,metrics=metrics(v)) for a,v in runs.items()}
        base,stress=series["5"],series["10"]
        x=np.column_stack([returns(base[a])-returns(base["benchmark"]) for a in ARMS])
        tests=inference(x,family) if len(ids)>=PLAN["block"] else [None]*len(ARMS)
        verdicts={}
        for a,t in zip(ARMS,tests):
            m=base[a]["metrics"]
            s=stress[a]["metrics"]
            stress_excess=s["expectancy"]-stress["benchmark"]["metrics"]["expectancy"]
            # Last exchange session of 2036 must be independently attested,
            # never infer completion from date alone or stop at first success.
            complete=(split=="holdout" and days[ids[0]]<=date(2027,1,7) and days[ids[-1]]>=date(2036,12,24)
                      and manifest.get("full_holdout_complete") is True
                      and manifest.get("holdout_released") is True)
            if not complete:
                verdict="DESCRIPTIVE_ONLY" if split!="holdout" else "PENDING_FULL_HOLDOUT"
            elif t is None or m["natural_trades"]<100 or len(ids)<756:
                verdict="UNDERPOWERED"
            else:
                passed=(m["expectancy"]>0 and s["expectancy"]>0 and stress_excess>0
                        and t["lower"]>0 and t["p_adj"]<.05
                        and m["trade_pf"] is not None and m["trade_pf"]>=1.25
                        and m["max_drawdown"]<=.2)
                verdict="FORWARD_REVIEW_REQUIRED" if passed else "NOT_SUPPORTED"
            verdicts[a]=dict(verdict=verdict,inference=t,stress_excess=stress_excess)
        results[split]=dict(status="RESEARCH_ONLY",first=days[ids[0]].isoformat(),
            last=days[ids[-1]].isoformat(),costs=series,verdicts=verdicts)
    return dict(protocol_sha256=PLAN["protocol_sha256"],code_sha256=digest(__file__),
                promotion="BLOCKED",manifest=manifest,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    p.add_argument("output",type=Path,help="new private report JSON")
    p.add_argument("--family-size",type=int,default=PLAN["family_floor"])
    args=p.parse_args()
    if args.output.exists():
        p.error("output exists; do not overwrite evidence or previous results")
    try:
        days,bars,manifest=load_evidence(args.evidence)
        report=research(days,bars,manifest,args.family_size)
    except (ValueError,OSError,KeyError) as e:
        p.exit(2,f"BLOCKED: {e}\n")
    with args.output.open("x") as f:
        json.dump(report,f,indent=2,allow_nan=False)
    print(f"Research only; promotion BLOCKED. Report: {args.output}")


if __name__=="__main__":
    main()
