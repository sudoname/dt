"""Offline Pattern Exit replication. Run from repository root."""

import csv
import hashlib
import json
from pathlib import Path

import numpy as np

import spy_orb

DATA = Path("data/spy_1min.csv")
OUTPUT = Path("results/research/patternexit_945_orb_study")
GRID = range(20, 381, 5)
COSTS = (0, 5, 10, 20)
DRAWS = 2000


def load():
    with DATA.open(newline="") as f:
        for row in csv.DictReader(f):
            stamp = row["iminu"]
            if (
                len(stamp) != 14
                or not stamp.isdigit()
                or stamp[8:] > "235900"
                or (
                    stamp[10:12] >= "60"
                    or stamp[-2:] != "00"
                    or stamp[:8] != row["idte"]
                )
            ):
                raise ValueError(stamp)
    # Frozen reader validates calendar dates, ET minute coverage, duplicates and OHLC.
    days, excluded = spy_orb.read_days(DATA)
    if (min(days), max(days)) != ("2024-03-11", "2026-03-13"):
        raise ValueError("Unexpected study window")
    return days, excluded


def opening(bars):
    return max(b[1] for b in bars[:15]), min(b[2] for b in bars[:15])


def signal(bars):
    high, low = opening(bars)
    for i in GRID:
        close = bars[i - 1][3]
        if close > high or close < low:
            return i, 1 if close > high else -1


def resolve(bars, i, side, stop, target):
    for j in range(i, 385):
        op, high, low, _ = bars[j]
        stop_hit = low <= stop if side == 1 else high >= stop
        target_hit = high >= target if side == 1 else low <= target
        if stop_hit:
            return j, min(op, stop) if side == 1 else max(op, stop), "stop"
        if target_hit:
            return j, target, "target"
    return 385, bars[385][0], "flat"


def trade(bars, i, side, multiple=2, same_close=False):
    high, low = opening(bars)
    entry = bars[i - 1][3] if same_close else bars[i][0]
    stop = low if side == 1 else high
    risk = round(side * (entry - stop), 10)
    if risk <= 0:
        return None
    # Integer units keep exact divisors such as $0.10 from losing a share.
    scale = 10**10
    qty = max(1, 50 * scale // round(risk * scale))
    target = round(entry + side * multiple * risk, 10)
    j, price, outcome = resolve(bars, i, side, stop, target)
    gross = round(side * qty * (price - entry), 8)
    turnover = qty * (entry + price)
    pnl = {
        str(b): round(gross - turnover * b / 10000 - (2 if b else 0), 8) for b in COSTS
    }
    return dict(
        i=i,
        j=j,
        side=side,
        width=round(high - low, 10),
        entry=entry,
        stop=stop,
        target=target,
        exit=price,
        outcome=outcome,
        shares=qty,
        planned=qty * risk,
        over_risk=risk > 50,
        notional=qty * entry,
        pnl=pnl,
    )


def interval(x):
    return np.percentile(x, [2.5, 97.5]).tolist()


def indices(n, block):
    rng = np.random.default_rng(19)
    starts = rng.integers(n, size=(DRAWS, (n + block - 1) // block))
    return ((starts[:, :, None] + np.arange(block)) % n).reshape(DRAWS, -1)[:, :n]


def bootstrap(daily, rs, active, block):
    ix = indices(len(daily), block)
    samples = daily[ix]
    means = samples.mean(1)
    counts = active[ix].sum(1)
    losses = -np.minimum(samples, 0).sum(1)
    gains = np.maximum(samples, 0).sum(1)
    return dict(
        session_usd=interval(means),
        trade_r=(
            interval(rs[ix].sum(1)[counts > 0] / counts[counts > 0])
            if counts.any()
            else None
        ),
        pf=interval(gains[losses > 0] / losses[losses > 0]) if losses.any() else None,
        undefined_pf_draws=int(sum(losses == 0)),
        p=float((1 + sum(means - daily.mean() >= daily.mean())) / (DRAWS + 1)),
    )


def path_stats(daily, active):
    equity = np.r_[5000.0, 5000 + daily.cumsum()]
    dd = np.maximum.accumulate(equity) - equity
    trough = int(dd.argmax())
    peak = int(np.flatnonzero(dd[: trough + 1] == 0)[-1])
    recovered = np.flatnonzero(dd[trough:] == 0)
    streak = worst = 0
    for x in daily[active]:
        streak = streak + 1 if x < 0 else 0
        worst = max(streak, worst)
    return dict(
        drawdown=dd.max(),
        peak_to_recovery=int(trough + recovered[0] - peak) if recovered.size else None,
        peak_to_trough=trough - peak,
        losing_streak=worst,
        equity=equity[1:].tolist(),
    )


def mean(x):
    return float(np.mean(x)) if len(x) else None


def summarize(dates, book, signals):
    trades = [book[d] for d in dates if d in book]
    active = np.array([d in book for d in dates])
    n = len(trades)
    risk = np.array([t["planned"] for t in trades])
    costs = {}
    for b in COSTS:
        x = np.array([t["pnl"][str(b)] for t in trades], dtype=float)
        r = x / risk
        if not b:
            gross = x
        costs[str(b)] = dict(
            net=x.sum(),
            return_pct=x.sum() / 50,
            mean_usd=mean(x),
            mean_r=mean(r),
            win_rate=mean(x > 0),
            avg_win_r=mean(r[x > 0]),
            avg_loss_r=mean(r[x < 0]),
            commissions=2 * n if b else 0,
            slippage=sum((t["entry"] + t["exit"]) * t["shares"] for t in trades)
            * b
            / 10000,
            mean_cost_r=mean((gross - x) / risk),
            worst=float(x.min()) if n else None,
            flipped_pct=100 * sum((gross > 0) & (x < 0)) / n if n else None,
        )
        if b == 5:
            net = x
    daily = np.zeros(len(dates))
    daily[active] = net
    rs = np.zeros_like(daily)
    rs[active] = net / risk
    return dict(
        sessions=len(dates),
        signals=signals,
        trades=n,
        longs=sum(t["side"] == 1 for t in trades),
        shorts=sum(t["side"] == -1 for t in trades),
        over_cash=sum(t["notional"] > 5000 for t in trades),
        max_notional=max((t["notional"] for t in trades), default=None),
        over_risk=sum(t["over_risk"] for t in trades),
        exits_pct={
            k: 100 * sum(t["outcome"] == k for t in trades) / n if n else None
            for k in ("stop", "target", "flat")
        },
        costs=costs,
        pf=float(net[net > 0].sum() / -net[net < 0].sum()) if (net < 0).any() else None,
        iid=bootstrap(daily, rs, active, 1),
        block5=bootstrap(daily, rs, active, 5),
        **path_stats(daily, active),
    )


def verdict(n, net, lower):
    if n < 30:
        return "underpowered in this window"
    return (
        "supported" if net > 0 and lower > 0 else "not supported"
    ) + " in this window"


def random_paths(days, headline):
    rng = np.random.default_rng(945)
    paths = {}
    for d, bars in days.items():
        if d not in headline:
            paths[d] = np.zeros((DRAWS, len(COSTS)))
            continue
        options = [trade(bars, i, headline[d]["side"]) for i in GRID]
        values = [[t["pnl"][str(b)] for b in COSTS] for t in options if t]
        paths[d] = np.array(values)[rng.integers(len(values), size=DRAWS)]
    return paths


def compare(dates, paths, arms):
    draws = np.array([paths[d] for d in dates])
    totals = draws.sum(0)
    control = draws[:, :, 1].mean(1)
    actual, frozen = [
        np.diff([5000] + arms[k]["equity"]) for k in ("headline", "frozen")
    ]
    paired = {}
    for name, baseline in [("random", control), ("frozen", frozen)]:
        diff = actual - baseline
        paired[name] = dict(
            mean=diff.mean(),
            iid=interval(diff[indices(len(diff), 1)].mean(1)),
            block5=interval(diff[indices(len(diff), 5)].mean(1)),
        )
    return dict(
        mean_net=dict(zip(map(str, COSTS), totals.mean(0).tolist())),
        path95=interval(totals[:, 1]),
        fraction_ge=float(np.mean(totals[:, 1] >= actual.sum() - 1e-7)),
        equity=(5000 + control.cumsum()).tolist(),
        paired=paired,
    )


def breakdown(book, key):
    groups = {}
    for d, t in book.items():
        groups.setdefault(key(d, t), []).append(t["pnl"]["5"])
    return {
        k: dict(n=len(v), net=sum(v), mean=mean(v), return_pct=sum(v) / 50)
        for k, v in sorted(groups.items())
    }


def run():
    days, excluded = load()
    archived = json.loads(Path("results/spy_orb.json").read_text())
    if archived["input_sha256"] != spy_orb.report_input_sha256(DATA):
        raise ValueError("Frozen baseline input mismatch")
    books = {
        k: {}
        for k in (
            "headline",
            "long",
            "short",
            "same_close",
            "appendix1",
            "appendix3",
            "frozen",
        )
    }
    for t in archived["trades"]:
        books["frozen"][t["date"]] = dict(
            t,
            side=1,
            notional=t["entry"] * t["shares"],
            planned=(t["entry"] - t["stop"]) * t["shares"],
            over_risk=False,
        )
    signals = {}
    for d, bars in days.items():
        s = signal(bars)
        if not s:
            continue
        i, side = s
        signals[d] = side
        books["same_close"][d] = trade(bars, i, side, same_close=True)
        t = trade(bars, i, side)
        if t:
            books["headline"][d] = books["long" if side == 1 else "short"][d] = t
            for m in (1, 3):
                books[f"appendix{m}"][d] = trade(bars, i, side, m)
    h = books["headline"]
    paths = random_paths(days, h)
    cohorts = {}
    for name, years in dict(
        train=("2024",),
        validation=("2025",),
        development=("2024", "2025"),
        holdout=("2026",),
        all=("20",),
    ).items():
        dates = [d for d in days if d.startswith(years)]
        arms = {}
        for k, book in books.items():
            direction = {"long": 1, "short": -1}.get(k)
            count = sum(d in signals and direction in (None, signals[d]) for d in dates)
            if k == "frozen":
                count = sum(spy_orb.signal(days[d]) is not None for d in dates)
            arms[k] = summarize(dates, book, count)
        cohorts[name] = dict(dates=dates, arms=arms, random=compare(dates, paths, arms))
    a = cohorts["holdout"]["arms"]["headline"]
    p = a["iid"]["p"]
    return dict(
        sha256=hashlib.sha256(DATA.read_bytes()).hexdigest(),
        excluded=excluded,
        verdict=verdict(
            a["trades"], a["costs"]["5"]["net"], a["iid"]["session_usd"][0]
        ),
        raw_p=p,
        family=31,
        adjusted_p=min(1, 31 * p),
        deployment=False,
        invalid_gaps=sorted(signals.keys() - h.keys()),
        cohorts=cohorts,
        ledgers={
            k: books[k] for k in ("headline", "same_close", "appendix1", "appendix3")
        },
        monthly=breakdown(h, lambda d, t: d[:7]),
        annual=breakdown(h, lambda d, t: d[:4]),
        hour=breakdown(h, lambda d, t: f"{(570+t['i'])//60:02d}"),
        width=breakdown(
            h,
            lambda d, t: "<1" if t["width"] < 1 else "1–<2" if t["width"] < 2 else "2+",
        ),
    )


def chart(c):
    series = [
        c["arms"]["headline"]["equity"],
        c["arms"]["frozen"]["equity"],
        c["random"]["equity"],
    ]
    values = [5000] + sum(series, [])
    low, high = min(values), max(values)

    def y(v):
        return 225 - 175 * (v - low) / (high - low)

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 265">',
        '<rect width="760" height="265" fill="white"/>',
    ]
    for v in (low, 5000, high):
        svg.append(
            f'<path d="M75 {y(v)}H740" stroke="#ddd"/><text x="8" y="{y(v)+4}" font-size="13">${v:,.0f}</text>'
        )
    for i, (line, color, label) in enumerate(
        zip(
            series,
            ["#006454", "#3858b1", "#bc5824"],
            ["Headline", "Frozen ORB", "Random mean"],
        )
    ):
        points = " ".join(
            f"{75+665*j/len(line):.2f},{y(v):.2f}" for j, v in enumerate([5000] + line)
        )
        svg.append(
            f'<text x="{75+210*i}" y="24" fill="{color}">{label}</text><polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
    return "\n".join(
        svg
        + [
            '<text x="75" y="253">Start</text><text x="635" y="253">Session 49</text></svg>'
        ]
    )


def report(r):
    c = r["cohorts"]["holdout"]
    h = c["arms"]["headline"]
    v = h["costs"]["5"]
    rand = c["random"]

    def ci(pair):
        return f"[{pair[0]:.2f}, {pair[1]:.2f}]"

    lines = [
        f"""# Pattern Exit 9:45 ORB on SPY

**Historical verdict — {r['verdict']}.** The reused 2026 holdout had {h['trades']} trades.
Gross ${h['costs']['0']['net']:.2f} less ${v['slippage']:.2f} assumed spread/slippage and ${v['commissions']} commissions left ${v['net']:.2f}.
Mean net was ${v['mean_usd']:.3f}/session, 95% IID {ci(h['iid']['session_usd'])}, five-session blocks {ci(h['block5']['session_usd'])}.
Mean net R was {v['mean_r']:.4f} (IID {ci(h['iid']['trade_r'])}). Variable planned dollars explain the different signs.
Profit factor {h['pf']:.3f}, IID {ci(h['iid']['pf'])}. Cost averaged {v['mean_cost_r']:.3f}R and reversed {v['flipped_pct']:.1f}% of all trades from gains to losses.

**Separate significance check.** One-sided centered session bootstrap p={r['raw_p']:.4f}, Bonferroni p={r['adjusted_p']:.4f} at 5%.
The [registration](../../studies/REGISTRY.md#registration-for-patternexit-945-orb) counts 24 prior rows and seven current views (headline, same close, two directions, two targets, random).
This adjustment cannot account for every earlier within-study search. Both percentile methods use 2,000 draws with seed 19 and zero on idle days. PF intervals omit draws without losses.

**Deployment blocked.** {h['over_cash']} trades exceeded $5,000 cash, peaking at ${h['max_notional']:,.2f}. Worst net trade ${v['worst']:.2f}, maximum drawdown ${h['drawdown']:.2f}, longest losing streak {h['losing_streak']}.
Unrestricted shorting and free borrow assumed. Margin, locates, financing and liquidation are unmodeled. Fixed-risk arithmetic continues through insolvency.
Adjusted significance, feasible sizing, reliable advantages over both controls and independent unseen confirmation are required. No paper or live action.

## Holdout equity at 5 bps plus $1 per side

![Realized equity by session](patternexit_945_orb_study.svg)

Matched random timing averaged ${rand['mean_net']['0']:.2f} gross and ${rand['mean_net']['5']:.2f} net (central 95% of path totals {ci(rand['path95'])}).
Mean paired headline advantage per session was ${rand['paired']['random']['mean']:.2f} versus random (IID {ci(rand['paired']['random']['iid'])}) and ${rand['paired']['frozen']['mean']:.2f} versus frozen ORB (IID {ci(rand['paired']['frozen']['iid'])}).
The timing comparison favors the breakout, but random opens near the stop create very large positions and friction. It cannot isolate predictive skill from exposure or establish a directional edge.
Each of 2,000 paths (seed 945) retains date and direction and samples a valid grid open uniformly with the same sizing and exits. The archived ORB caps shares at cash and includes costs in sizing.

## Headline returns and execution sensitivity

Unadjusted SPY minutes, 2024-03-11 through 2026-03-13. {r['excluded']} sessions excluded, {len(r['invalid_gaps'])} invalid first fills.
The publisher claims +38%, +26%, −7% on unspecified NASDAQ exposure and sizing. SPY returns below divide P&L by a fixed $5,000. Both endpoint years are partial.
Each cell shows USD net / mean trade R, with $1 per side at nonzero bps.

| Cohort | Arm | Trades | 0 | 5 | 10 | 20 | 5 bps return |
|---|---|---:|---:|---:|---:|---:|---:|"""
    ]
    for name, co in r["cohorts"].items():
        for k in ("headline", "frozen", "same_close", "long", "short"):
            a = co["arms"][k]
            cells = " | ".join(
                f"{x['net']:.2f} / {x['mean_r']:.3f}" for x in a["costs"].values()
            )
            lines.append(
                f"| {name} | {k} | {a['trades']} | {cells} | {a['costs']['5']['return_pct']:.2f}% |"
            )
    lines.append(
        """
## Headline risk at 5 bps

Recovery measures sessions from peak to regained equity. A dash indicates no recovery by cohort end.

| Cohort | Long / short | Win % | Mean win / loss R | Target / stop / flat % | Drawdown USD | Recovery | Loss streak | Above cash |
|---|---:|---:|---:|---:|---:|---:|---:|---:|"""
    )
    for name, co in r["cohorts"].items():
        a = co["arms"]["headline"]
        x = a["costs"]["5"]
        mix = " / ".join(f"{a['exits_pct'][k]:.1f}" for k in ("target", "stop", "flat"))
        lines.append(
            f"| {name} | {a['longs']} / {a['shorts']} | {100*x['win_rate']:.1f} | {x['avg_win_r']:.3f} / {x['avg_loss_r']:.3f} | {mix} | {a['drawdown']:.2f} | {a['peak_to_recovery'] or '—'} | {a['losing_streak']} | {a['over_cash']} |"
        )
    lines.append(
        """
## Observations only

Full-window headline at 5 bps. Width in dollars, hours ET. No filters selected.

| Group | Period or bin | Trades | Net USD | Mean USD | Return % |
|---|---|---:|---:|---:|---:|"""
    )
    for group in ("width", "hour", "annual", "monthly"):
        for label, x in r[group].items():
            lines.append(
                f"| {group} | {label} | {x['n']} | {x['net']:.2f} | {x['mean']:.2f} | {x['return_pct']:.2f} |"
            )
    lines.append(
        """
## Quarantined target appendix

Descriptive net USD at 5 bps only. No target selection.

| Cohort | 1R | 3R |
|---|---:|---:|"""
    )
    for name, co in r["cohorts"].items():
        lines.append(
            f"| {name} | {co['arms']['appendix1']['costs']['5']['net']:.2f} | {co['arms']['appendix3']['costs']['5']['net']:.2f} |"
        )
    lines.append(
        """
Run `python patternexit_945_orb.py` with NumPy and ET timezone data from the repository root.
[Full metrics and ledgers](patternexit_945_orb_study.json) use zero-based minute offsets from 09:30 ET. [Draft source](../../studies/PATTERNEXIT_945_ORB_SPEC.md) is superseded by the registration where amended.
"""
    )
    return "\n".join(lines)


if __name__ == "__main__":
    result = run()
    for suffix, body in [
        (
            ".json",
            json.dumps(result, allow_nan=False, indent=2, default=lambda x: x.item())
            + "\n",
        ),
        (".md", report(result)),
        (".svg", chart(result["cohorts"]["holdout"])),
    ]:
        OUTPUT.with_suffix(suffix).write_text(body, encoding="utf8", newline="\n")
