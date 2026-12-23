"""Preregistered filtered 9:45 ORB calibration; offline, never submits orders."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np

import patternexit_945_orb as pattern
import spy_orb

SPEC = Path("studies/ORB_945_FILTERED_SPEC.md")
REGISTRY = Path("studies/REGISTRY.md")
INDEX = Path("studies/index.json")
DATA = pattern.DATA
OUTPUT = Path("results/research/filtered_945_orb_study")
COSTS = pattern.COSTS
DRAWS = pattern.DRAWS
GRID = pattern.GRID
FRESH_START = "2026-03-16"
MIN_FRESH = 40
FAMILY = 32


@dataclass(frozen=True)
class Arm:
    name: str
    width: bool = False
    morning: bool = False
    trend: bool = False
    multiple: float = 2.0
    cap: bool = True


ARMS = (
    Arm("arm0_baseline_2r"),
    Arm("arm1_min_width_30bps", width=True),
    Arm("arm2_morning_cutoff_1100", morning=True),
    Arm("arm3_sma20_trend_align", trend=True),
    Arm("arm4_combined_1_5r", width=True, morning=True, trend=True, multiple=1.5),
    Arm("arm0_baseline_2r_uncapped", cap=False),
)
HEADLINE = ARMS[4].name
BASELINE = ARMS[0].name
UNCAPPED = ARMS[-1].name
FROZEN = "spy_orb"
NAMES = tuple(arm.name for arm in ARMS) + (FROZEN,)


def registry_lock():
    """Fail closed if either registry does not match the exact frozen spec."""
    digest = hashlib.sha256(SPEC.read_bytes()).hexdigest()
    entries = json.loads(INDEX.read_text(encoding="utf8"))["studies"]
    registration = next(e["registration"] for e in entries if e["id"] == "filtered-945-orb")
    section = REGISTRY.read_text(encoding="utf8").split("## Registration for filtered-945-orb", 1)[1]
    if (
        registration["protocol_sha256"] != digest
        or registration["frozen_rules_sha256"] != digest
        or registration["prior_registry_entries"] != 25
        or registration["family_size"] != FAMILY
        or f"Protocol SHA-256: `{digest}`" not in section
    ):
        raise ValueError("Filtered ORB registry lock mismatch")
    return digest


def prior_20d_sma(days):
    """Use only closes of the previous 20 complete sessions; no current-day close."""
    past = deque(maxlen=20)
    out = {}
    for day in sorted(days):
        out[day] = float(sum(past) / 20) if len(past) == 20 else None
        past.append(Decimal(str(days[day][-1][3])))
    return out


def opening_range(bars):
    high, low = pattern.opening(bars)
    return high, low, bars[0][0]


def width_ok(high, low, session_open):
    # Decimal avoids float subtraction moving exact 0.300% to the wrong side.
    return Decimal(str(high)) - Decimal(str(low)) >= Decimal(str(session_open)) * Decimal("0.0030")


def signal(bars, arm, sma=None):
    high, low, session_open = opening_range(bars)
    if arm.width and not width_ok(high, low, session_open):
        return None
    if arm.trend and (sma is None or session_open == sma):
        return None
    for i in GRID:
        if arm.morning and i > 90:
            break
        close = bars[i - 1][3]
        side = 1 if close > high else -1 if close < low else 0
        if not side:
            continue
        if arm.trend and side * (session_open - sma) <= 0:
            continue
        return i, side
    return None


def size(entry, risk, cap=True):
    """Return shares, binding cap, and wide risk floor; risk is signed and positive."""
    if entry <= 0 or risk <= 0:
        raise ValueError("Entry and signed risk must be positive")
    raw = max(1, int(Decimal(50) // Decimal(str(risk))))
    limit = int(Decimal(10000) // Decimal(str(entry)))
    if cap and limit == 0:
        return 0, True, risk > 50
    return min(raw, limit) if cap else raw, cap and raw > limit, risk > 50


def trade(bars, i, side, arm, share_matched=None):
    high, low, session_open = opening_range(bars)
    entry = bars[i][0]
    stop = low if side == 1 else high
    risk = round(side * (entry - stop), 10)
    if risk <= 0:
        return None
    qty, capped, wide = size(entry, risk, arm.cap)
    if share_matched is not None:
        # Exact entry shares of paired headline trade, not random risk sizing.
        qty = share_matched
        if qty < 1 or (arm.cap and Decimal(qty) * Decimal(str(entry)) > 10000):
            return None
        capped = False  # sizing is inherited, not risk/cap optimized
    if qty == 0:
        return None
    target = round(entry + side * arm.multiple * risk, 10)
    j, price, outcome = pattern.resolve(bars, i, side, stop, target)
    gross = round(side * qty * (price - entry), 8)
    turnover = qty * (entry + price)
    pnl = {
        str(b): round(gross - turnover * b / 10000 - (2 if b else 0), 8)
        for b in COSTS
    }
    return dict(
        i=i, j=j, side=side, entry=entry, exit=price, stop=stop, target=target,
        width=round(high-low, 10), width_pct=100*(high-low)/session_open,
        outcome=outcome, shares=qty, planned=qty*risk, over_risk=wide,
        cap_hit=capped, notional=qty*entry, pnl=pnl,
    )


def replay(days, fresh_limit=None):
    smas = prior_20d_sma(days)
    books = {arm.name: {} for arm in ARMS}
    signals = {arm.name: {} for arm in ARMS}
    fresh_trades = 0
    for d, bars in sorted(days.items()):
        for arm in ARMS:
            s = signal(bars, arm, smas[d])
            if s is not None:
                signals[arm.name][d] = s
                t = trade(bars, *s, arm)
                if t is not None:
                    books[arm.name][d] = t
        if fresh_limit is not None and d >= FRESH_START and d in books[HEADLINE]:
            fresh_trades += 1
            if fresh_trades == fresh_limit:
                break
    return books, signals, smas


def frozen_book(archived):
    return {
        t["date"]: dict(
            t, side=1, notional=t["entry"]*t["shares"],
            planned=(t["entry"]-t["stop"])*t["shares"],
            over_risk=False, cap_hit=False,
        )
        for t in archived["trades"]
    }


def mean(values):
    return float(np.mean(values)) if len(values) else None


def profit_factor(values):
    losses = -values[values < 0].sum()
    return float(values[values > 0].sum()/losses) if losses else None


def daily_values(dates, book, bps=5):
    return np.array([book[d]["pnl"][str(bps)] if d in book else 0.0 for d in dates])


def trade_stats(trades):
    x = np.array([t["pnl"]["5"] for t in trades], dtype=float)
    risks = np.array([t["planned"] for t in trades], dtype=float)
    r = x / risks
    return dict(
        trades=len(trades), net=float(x.sum()), win_rate=mean(x > 0),
        avg_win_r=mean(r[x > 0]), avg_loss_r=mean(r[x < 0]),
        mean_r=mean(r), pf=profit_factor(x),
    )


def summarize(dates, book, signals):
    trades = [book[d] for d in dates if d in book]
    active = np.array([d in book for d in dates], dtype=bool)
    risks = np.array([t["planned"] for t in trades], dtype=float)
    n = len(trades)
    costs = {}
    for b in COSTS:
        x = np.array([t["pnl"][str(b)] for t in trades], dtype=float)
        r = x / risks
        costs[str(b)] = dict(
            net=float(x.sum()), mean_usd=mean(x), mean_r=mean(r),
            return_pct=float(x.sum()/50), win_rate=mean(x > 0),
            avg_win_r=mean(r[x > 0]), avg_loss_r=mean(r[x < 0]),
            pf=profit_factor(x), worst=float(x.min()) if n else None,
        )
    daily = daily_values(dates, book)
    daily_r = np.zeros(len(dates))
    daily_r[active] = daily[active] / risks
    iid = pattern.bootstrap(daily, daily_r, active, 1) if dates else None
    if iid is not None:
        iid["adjusted_p"] = min(1, FAMILY*iid["p"])
    paths = pattern.path_stats(daily, active)
    return dict(
        sessions=len(dates), signals=sum(d in signals for d in dates),
        invalid_fills=sum(d in signals and d not in book for d in dates),
        trades=n, longs=sum(t["side"] == 1 for t in trades),
        shorts=sum(t["side"] == -1 for t in trades),
        cap_hits=sum(t["cap_hit"] for t in trades),
        over_risk=sum(t["over_risk"] for t in trades),
        max_notional=max((t["notional"] for t in trades), default=None),
        exits_pct={
            out: 100*sum(t["outcome"] == actual for t in trades)/n if n else None
            for out, actual in (("target", "target"), ("stop", "stop"), ("flat_1555", "flat"))
        },
        direction_split={
            label: trade_stats([t for t in trades if t["side"] == side])
            for label, side in (("long", 1), ("short", -1))
        },
        costs=costs, iid=iid, **paths,
    )


def control_candidates(bars, actual):
    """All valid morning grid opens, paired with exactly the actual shares."""
    return [
        t for i in GRID if i <= 90
        if (t := trade(bars, i, actual["side"], ARMS[4], share_matched=actual["shares"]))
        is not None
    ]


def random_paths(days, headline):
    rng = np.random.default_rng(945)
    paths = {}
    for d, actual in sorted(headline.items()):
        candidates = control_candidates(days[d], actual)
        assert any(t["i"] == actual["i"] for t in candidates)
        values = np.array([[t["pnl"][str(b)] for b in COSTS] for t in candidates])
        risks = np.array([t["planned"] for t in candidates])
        draws = rng.integers(len(candidates), size=DRAWS)
        paths[d] = dict(
            pnl=values[draws], r=(values/risks[:, None])[draws],
            candidates=len(candidates), shares=actual["shares"],
        )
    return paths


def control_summary(dates, paths, book):
    matching = [d for d in dates if d in paths]
    n = len(matching)
    dollars = np.zeros((DRAWS, len(COSTS)))
    multiples = np.zeros_like(dollars)
    session_means = np.zeros(len(dates))
    for i, d in enumerate(dates):
        if d in paths:
            p = paths[d]
            dollars += p["pnl"]
            multiples += p["r"]
            session_means[i] = p["pnl"][:, 1].mean()
    a = daily_values(dates, book)
    diff = a-session_means
    return dict(
        mode="share_matched", trades_per_path=n, draws=DRAWS,
        matched_shares={d: paths[d]["shares"] for d in matching},
        eligible_grid_opens={d: paths[d]["candidates"] for d in matching},
        costs={
            str(b): dict(
                mean_net=float(dollars[:, i].mean()),
                mean_trade_r=float(multiples[:, i].mean()/n) if n else None,
                path_net_95ci=pattern.interval(dollars[:, i]) if n else None,
                path_mean_r_95ci=pattern.interval(multiples[:, i]/n) if n else None,
            )
            for i, b in enumerate(COSTS)
        },
        paired_headline_minus_random_mean_per_session=mean(diff),
        paired_session_95ci=(
            pattern.interval(diff[pattern.indices(len(dates), 1)].mean(1))
            if dates else None
        ),
        equity=(5000 + session_means.cumsum()).tolist(),
    )


def verdict(headline, baseline, frozen, verified_fresh):
    if not verified_fresh or headline["trades"] < MIN_FRESH:
        return "pending_fresh_holdout", "underpowered in this window"
    net = headline["costs"]["5"]["net"]
    supported = (
        net > 0 and headline["iid"]["session_usd"][0] > 0
        and all(net > arm["costs"]["5"]["net"] for arm in (baseline, frozen))
    )
    value = "supported" if supported else "not supported"
    return value, value


def load_fresh(path):
    # Fresh-only raw file. Reject overlap even if a malformed session would be discarded.
    with path.open(newline="", encoding="utf8") as fh:
        for row in csv.DictReader(fh):
            stamp = row["iminu"]
            if (
                len(stamp) != 14 or not stamp.isdigit() or stamp[8:] > "235900"
                or stamp[10:12] >= "60" or stamp[-2:] != "00" or stamp[:8] != row["idte"]
                or stamp[:8] < "20260316"
            ):
                raise ValueError(f"Invalid or overlapping fresh input timestamp: {stamp}")
    days, excluded = spy_orb.read_days(path)
    if days and min(days) < FRESH_START:
        raise ValueError("Fresh data overlaps calibration")
    return days, excluded


def run(fresh_csv=None, fresh_provenance=None):
    lock = registry_lock()
    hist, excluded = pattern.load()
    historical_sha = hashlib.sha256(DATA.read_bytes()).hexdigest()
    archived = json.loads(Path("results/spy_orb.json").read_text(encoding="utf8"))
    previous = json.loads(pattern.OUTPUT.with_suffix(".json").read_text(encoding="utf8"))
    if archived["input_sha256"] != spy_orb.report_input_sha256(DATA) or previous["sha256"] != historical_sha:
        raise ValueError("Frozen baseline input mismatch")
    if (fresh_csv is None) != (fresh_provenance is None) or (
        fresh_provenance is not None and not fresh_provenance.strip()
    ):
        raise ValueError("Supply fresh-only CSV and independent unseen-data provenance together")
    fresh, fresh_excluded = load_fresh(fresh_csv) if fresh_csv else ({}, 0)
    books, signals, smas = replay({**hist, **fresh}, fresh_limit=MIN_FRESH)
    # Once 40 headline trades exist, truncate at the 40th, not the best date.
    fresh_traded = [d for d in fresh if d in books[HEADLINE]]
    cutoff = fresh_traded[MIN_FRESH-1] if len(fresh_traded) >= MIN_FRESH else None
    fresh = {d: bars for d, bars in fresh.items() if cutoff is None or d <= cutoff}
    days = {**hist, **fresh}
    books = {k: {d: t for d, t in book.items() if d in days} for k, book in books.items()}
    signals = {k: {d: s for d, s in sig.items() if d in days} for k, sig in signals.items()}
    # Exact reproduction of the Study 9 uncapped ledger (new diagnostic fields omitted).
    old = previous["ledgers"]["headline"]
    uncapped = {d: t for d, t in books[UNCAPPED].items() if d in hist}
    if set(uncapped) != set(old) or any(
        any(uncapped[d][k] != v for k, v in prev.items()) for d, prev in old.items()
    ):
        raise ValueError("Uncapped baseline differs from Study 9 ledger")
    books[FROZEN] = frozen_book(archived)
    if fresh:
        books[FROZEN].update(frozen_book(spy_orb.replay_days(fresh_csv, fresh, fresh_excluded)))
    signals[FROZEN] = {d: True for d, bars in days.items() if spy_orb.signal(bars) is not None}
    paths = random_paths(days, books[HEADLINE])
    cohorts = {}
    for name, dates in (
        ("calibration_2024", [d for d in hist if d.startswith("2024")]),
        ("calibration_2025", [d for d in hist if d.startswith("2025")]),
        ("spent_2026", [d for d in hist if d.startswith("2026")]),
        ("calibration_all", list(hist)),
        ("fresh_holdout", list(fresh)),
    ):
        arms = {k: summarize(dates, books[k], signals[k]) for k in NAMES}
        cohorts[name] = dict(
            dates=dates, spent=name != "fresh_holdout", arms=arms,
            random=control_summary(dates, paths, books[HEADLINE]),
            trend_warmup_sessions=sum(smas[d] is None for d in dates),
        )
    final = cohorts["fresh_holdout"]["arms"]
    status, label = verdict(final[HEADLINE], final[BASELINE], final[FROZEN], bool(fresh_provenance))
    return dict(
        spec_sha256=lock, data_sha256=historical_sha, excluded=excluded,
        adjustments="Unadjusted per README; adjustment lineage unverified",
        prior_registry_entries=25, family_size=FAMILY, bootstrap_draws=DRAWS,
        status=status, verdict=label, deployment=False,
        fresh=dict(start=FRESH_START, end=cutoff or max(fresh, default=None),
                   minimum_trades=MIN_FRESH, provenance=fresh_provenance,
                   sha256=hashlib.sha256(fresh_csv.read_bytes()).hexdigest() if fresh_csv else None,
                   excluded=fresh_excluded),
        study9_uncapped_ledger_reconciled=True,
        cohorts=cohorts, ledgers=books,
        prior_20d_sma={d: smas[d] for d in days},
    )


def fmt(value, digits=2):
    return "—" if value is None else f"{value:,.{digits}f}"


def comparison_table(result):
    cohorts = result["cohorts"]
    names = tuple(cohorts)
    lines = [
        "| Arm | " + " | ".join(names) + " |",
        "|---|" + "---:|"*len(names),
    ]
    for k in NAMES:
        lines.append("| " + k + " | " + " | ".join(
            f"${fmt(cohorts[c]['arms'][k]['costs']['5']['net'])} ({cohorts[c]['arms'][k]['trades']})"
            for c in names
        ) + " |")
    return "\n".join(lines)


def report(r):
    lines = [
        "# Filtered 9:45 ORB structural study",
        "",
        f"**Status: {r['status']} / {r['verdict']}.** Research only; deployment not authorized.",
        "",
        "All data through 2026-03-13, including the former 49-session holdout, are "
        "**historical calibration / spent**. Fresh chronological holdout starts 2026-03-16 "
        "and requires 40 headline trades. No historical result can satisfy the gate.",
        "",
        f"Spec SHA-256: `{r['spec_sha256']}`; data SHA-256: `{r['data_sha256']}`. "
        f"{r['excluded']} sessions excluded. {r['adjustments']}. "
        f"Fresh provenance: {r['fresh']['provenance'] or 'not supplied'}. "
        f"Fresh trading sessions: {r['cohorts']['fresh_holdout']['arms'][HEADLINE]['trades']}.",
        "",
        "## Calibration comparison — net USD (trades), 5 bps + $1 per side",
        "",
        comparison_table(r),
        "",
        "Uncapped arm0 exactly reconciles the Study 9 ledger. Capped arm0 is the "
        "preregistered comparator. Frozen spy_orb retains its cash cap, cost-aware sizing, "
        "long-only signals, midpoint stop, and 1R target. Fixed $5,000 sleeve; assumed "
        "borrow availability, no financing/locates/liquidation model.",
        "",
        "## Costs and risk units",
        "",
        "Each cost cell: net USD / mean net trade R. R is actual shares × stop distance.",
        "",
        "| Cohort | Arm | Trades | 0 bps | 5 bps | 10 bps | 20 bps |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, co in r["cohorts"].items():
        for k, a in co["arms"].items():
            cells = " | ".join(f"{fmt(x['net'])} / {fmt(x['mean_r'], 4)}" for x in a["costs"].values())
            lines.append(f"| {name} | {k} | {a['trades']} | {cells} |")
    lines += [
        "",
        "## Diagnostics at 5 bps + $1/side",
        "",
        "Exit mix = target / stop / flat at 15:55 (%). Drawdown uses realized session-close equity. "
        "A dash is undefined (e.g., no losing trades for PF). Cap hits count binding sizing caps; "
        "wide risk counts R > $50. Frozen ORB uses its own sizing, not the $10k ceiling.",
        "",
        "| Cohort | Arm | Long / short | Win % | Avg win / loss R | PF | Exit mix % | Cap / wide R | Max DD $ | Worst $ | Loss streak | 95% mean $/session CI | Raw / adj p |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, co in r["cohorts"].items():
        for k, a in co["arms"].items():
            x = a["costs"]["5"]
            mix = " / ".join(fmt(a["exits_pct"][s], 1) for s in ("target", "stop", "flat_1555"))
            win = None if x["win_rate"] is None else 100*x["win_rate"]
            ci = " / ".join(fmt(z) for z in a["iid"]["session_usd"]) if a["iid"] else "—"
            p = " / ".join(fmt(a["iid"][s], 4) for s in ("p", "adjusted_p")) if a["iid"] else "—"
            lines.append(
                f"| {name} | {k} | {a['longs']} / {a['shorts']} | {fmt(win, 1)} | "
                f"{fmt(x['avg_win_r'], 3)} / {fmt(x['avg_loss_r'], 3)} | {fmt(x['pf'])} | {mix} | "
                f"{a['cap_hits']} / {a['over_risk']} | {fmt(a['drawdown'])} | {fmt(x['worst'])} | "
                f"{a['losing_streak']} | {ci} | {p} |"
            )
    lines += [
        "",
        "### Direction split (descriptive only)",
        "",
        "| Cohort | Arm | Direction | Trades | Net USD | Win % | Avg win / loss R | PF |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, co in r["cohorts"].items():
        for k, a in co["arms"].items():
            for label, x in a["direction_split"].items():
                win = None if x["win_rate"] is None else 100*x["win_rate"]
                lines.append(
                    f"| {name} | {k} | {label} | {x['trades']} | {fmt(x['net'])} | "
                    f"{fmt(win, 1)} | {fmt(x['avg_win_r'], 3)} / {fmt(x['avg_loss_r'], 3)} | {fmt(x['pf'])} |"
                )
    lines += [
        "",
        "## Share-matched random timing diagnostic",
        "",
        "Retain date, direction and exactly the headline shares. Sample valid morning grid opens "
        "within the notional ceiling using seed 945, 2,000 paths. R uses each control's own stop distance. "
        "This conditions on hindsight direction and selection; it is not a prospectively tradeable "
        "control and does not isolate directional skill.",
        "",
        "| Cohort | Trades/path | 0 bps USD / R | 5 bps USD / R | 10 bps USD / R | 20 bps USD / R | Mean paired advantage $/session (95% CI) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, co in r["cohorts"].items():
        a = co["random"]
        cells = " | ".join(f"{fmt(x['mean_net'])} / {fmt(x['mean_trade_r'], 4)}" for x in a["costs"].values())
        ci = a["paired_session_95ci"]
        interval = f"[{fmt(ci[0])}, {fmt(ci[1])}]" if ci else "—"
        lines.append(f"| {name} | {a['trades_per_path']} | {cells} | {fmt(a['paired_headline_minus_random_mean_per_session'])} {interval} |")
    lines += [
        "",
        "Bootstrap: 2,000 percentile IID session draws including idle sessions, seed 19. "
        "Raw p is one-sided zero-centered bootstrap; Bonferroni m=32 (25 prior registry "
        "rows + seven current views); prior within-study searches are not fully counted. "
        "Historical inference is descriptive only.",
        "",
        "Fresh gate: >=40 traded headline sessions, positive net at 5 bps + $1/side, "
        "95% lower bound >0, strictly better net than BOTH capped arm0 and frozen spy_orb "
        "on identical sessions. Independent provenance required; no automatic deployment.",
        "",
        "Run `python filtered_945_orb.py` from repo root. "
        "For independently verified unseen data, use `--fresh-csv PATH --fresh-provenance REFERENCE` "
        "with fresh-only minutes and the documented independent provenance reference. "
        "[Full JSON metrics and ledgers](filtered_945_orb_study.json).",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh-csv", type=Path)
    parser.add_argument("--fresh-provenance")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    # A fresh replay must use a distinct destination, leaving calibration artifacts frozen.
    if args.fresh_csv and args.out.resolve() == OUTPUT.resolve():
        parser.error("Use --out with a separate fresh replay output stem")
    if args.out.resolve() != OUTPUT.resolve() and any(
        args.out.with_suffix(ext).exists() for ext in (".json", ".md")
    ):
        parser.error("Refusing to overwrite existing artifacts via --out")
    result = run(args.fresh_csv, args.fresh_provenance)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(
        json.dumps(result, separators=(",", ":"), allow_nan=False, default=lambda x: x.item()) + "\n",
        encoding="utf8", newline="\n",
    )
    args.out.with_suffix(".md").write_text(report(result), encoding="utf8", newline="\n")
    print(result["status"], result["verdict"])


if __name__ == "__main__":
    main()
