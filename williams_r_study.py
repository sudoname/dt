"""Registered daily Williams %R replication on the lab's frozen SPY minute bars."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path

from gap_study import split_cohorts
from spy_orb import read_days, session_bootstrap_mean

ROOT = Path(__file__).resolve().parent
CAPITAL = 5000.0
COSTS = (0, 5, 10)
DRAWS = 2000
LOOKBACKS = range(2, 26)
START, END = "2024-03-11", "2026-03-13"


@dataclass(frozen=True)
class Day:
    date: str
    open: float
    high: float
    low: float
    close: float


def read_daily(path):
    minutes, excluded = read_days(path)
    return [Day(date, bars[0][0], max(b[1] for b in bars),
                min(b[2] for b in bars), bars[-1][3])
            for date, bars in minutes.items() if START <= date <= END], excluded


def williams_r(bars, lookback):
    """Trailing indicator, including today's high, low and close."""
    if lookback < 1:
        raise ValueError("lookback must be positive")
    values = []
    for i, bar in enumerate(bars):
        value = None
        if i + 1 >= lookback:
            window = bars[i + 1 - lookback:i + 1]
            high = max(b.high for b in window)
            low = min(b.low for b in window)
            if high > low:
                value = -100 * (high - bar.close) / (high - low)
        values.append(value)
    return values


@dataclass(frozen=True)
class Position:
    signal_date: str
    entry_date: str
    entry: float


@dataclass(frozen=True)
class Session:
    bar: Day
    percent_r: float | None
    entry_signal: bool
    opened: Position | None
    closed: Position | None
    exit_reasons: tuple[str, ...]
    position_at_close: Position | None
    pending_next_open: str | None
    exposed: bool
    overnight_gap_pct: float | None


def replay(bars, lookback, *, next_open=False):
    position = pending = None
    sessions = []
    for i, (bar, value) in enumerate(zip(bars, williams_r(bars, lookback))):
        overnight_gap = None
        if position is not None:
            overnight_gap = 100 * (bar.open / bars[i - 1].close - 1)
        opened = closed = None
        if pending is not None:
            opened = position = Position(pending, bar.date, bar.open)
            pending = None

        # Exposure during this session starts with overnight risk or an open fill.
        exposed = position is not None
        entry_signal = i >= lookback and value is not None and value < -90
        reasons = []
        if position is not None:
            if bar.close > bars[i - 1].high:
                reasons.append("close_above_previous_high")
            if value is not None and value > -30:
                reasons.append("percent_r_above_minus_30")
            if reasons:
                closed, position = position, None
        elif entry_signal:  # A held position consumes the close, even if it exits.
            if next_open:
                pending = bar.date
            else:
                opened = position = Position(bar.date, bar.date, bar.close)
        sessions.append(Session(bar, value, entry_signal, opened, closed, tuple(reasons),
                                position, pending, exposed, overnight_gap))
    return sessions


def sleeve_pnl(entry, price, bps, *, sold=True):
    """Fixed entry budget including buy friction. An unsold mark incurs no sell cost."""
    rate = bps / 10_000
    fee = 1.0 if bps else 0.0
    shares = (CAPITAL - fee) / (entry * (1 + rate))
    if sold:
        return shares * price * (1 - rate) - fee - CAPITAL
    return shares * price - CAPITAL


def trade_ledger(sessions):
    trades = []
    for s in sessions:
        if s.closed:
            trades.append({**asdict(s.closed), "date": s.bar.date, "exit": s.bar.close,
                           "exit_reasons": list(s.exit_reasons),
                           "pnl": {str(b): round(sleeve_pnl(s.closed.entry, s.bar.close, b), 6)
                                   for b in COSTS}})
    return trades


def close_equity(sessions, bps):
    """Cash plus marked inventory; preserve cumulative realized P&L between positions."""
    equity = [CAPITAL]
    realized = 0.0
    for s in sessions:
        if s.closed:
            realized += sleeve_pnl(s.closed.entry, s.bar.close, bps)
        mark = (sleeve_pnl(s.position_at_close.entry, s.bar.close, bps, sold=False)
                if s.position_at_close else 0.0)
        equity.append(CAPITAL + realized + mark)
    return equity


def max_drawdown(equity):
    peak = equity[0]
    drawdown = 0.0
    for mark in equity[1:]:
        peak = max(peak, mark)
        drawdown = max(drawdown, peak - mark)
    return drawdown


def cost_summary(dates, trades, bps, equity, first_open, last_close):
    key = str(bps)
    nets = [t["pnl"][key] for t in trades]
    gains = sum(n for n in nets if n > 0)
    losses = -sum(n for n in nets if n < 0)
    pf = gains / losses if losses else ("infinity" if gains else None)
    total = sum(nets)
    benchmark = sleeve_pnl(first_open, last_close, bps)
    return {
        "win_rate_pct": 100 * sum(n > 0 for n in nets) / len(nets) if nets else None,
        "profit_factor": pf,
        "net_pnl": round(total, 2),
        "mean_net_bps_per_trade": total / CAPITAL * 10_000 / len(nets) if nets else None,
        "mean_net_pnl_per_session": total / len(dates),
        "mean_per_session_95ci": session_bootstrap_mean(dates, trades, bps, samples=DRAWS),
        "max_close_drawdown_usd": round(max_drawdown(equity), 2),
        "worst_trade_usd": round(min(nets), 2) if nets else None,
        "marked_pnl_usd": round(equity[-1] - equity[0], 2),
        "buy_hold_return_pct": 100 * benchmark / CAPITAL,
    }


def summarize_arm(bars, cohort_indices, lookback, *, next_open=False, include_trades=False):
    sessions = replay(bars, lookback, next_open=next_open)
    trades = trade_ledger(sessions)
    equity = {b: close_equity(sessions, b) for b in COSTS}
    summaries = {}
    for cohort, indices in cohort_indices.items():
        start, end = indices[0]["index"], indices[-1]["index"] + 1
        period = sessions[start:end]
        dates = [s.bar.date for s in period]
        subset = [t for t in trades if dates[0] <= t["date"] <= dates[-1]]
        exposed = sum(s.exposed for s in period)
        gaps = [s.overnight_gap_pct for s in period if s.overnight_gap_pct is not None]
        last = period[-1]
        summaries[cohort] = {
            "first": dates[0], "last": dates[-1], "sessions": len(period), "trades": len(subset),
            "sessions_exposed": exposed, "time_in_market_pct": 100 * exposed / len(period),
            "buy_hold_time_in_market_pct": 100,
            "position_at_end": asdict(last.position_at_close) if last.position_at_close else None,
            "pending_next_open_at_end": last.pending_next_open,
            "worst_held_overnight_gap_pct": min(gaps, default=None),
            "by_cost_bps_per_side": {
                str(b): cost_summary(dates, subset, b, equity[b][start:end + 1],
                                     period[0].bar.open, last.bar.close) for b in COSTS},
        }
    arm = {"lookback": lookback, "entry": "next_open" if next_open else "signal_close",
           "cohorts": summaries}
    if include_trades:
        arm["trades"] = trades
    return arm


def verdict(metrics):
    pf = metrics["profit_factor"]
    interval = metrics["mean_per_session_95ci"]
    supported = (pf == "infinity" or (pf is not None and pf > 1)) and interval and interval[0] > 0
    return "supported in this window" if supported else "not supported in this window"


def registration():
    rows = json.loads((ROOT / "studies/index.json").read_text(encoding="utf-8"))["studies"]
    row = next(row for row in rows if row["id"] == "williams-r")
    registered = row["registration"]
    # These hashes identify canonical LF text, including on a CRLF working tree.
    spec = (ROOT / "WILLIAMS_R_SPEC.md").read_text(encoding="utf-8")
    if hashlib.sha256(spec.encode()).hexdigest() != registered["protocol_sha256"]:
        raise ValueError("protocol differs from registered hash")
    return registered


def testing_disclosure(dates, trades, prior_count):
    pnl = {t["date"]: t["pnl"]["5"] for t in trades}
    sample = [pnl.get(date, 0.0) for date in dates]
    observed = sum(sample) / len(sample)
    centered = [value - observed for value in sample]
    rng = random.Random(19)
    exceed = sum(sum(rng.choices(centered, k=len(sample))) / len(sample) >= observed
                 for _ in range(DRAWS))
    p = (1 + exceed) / (1 + DRAWS)
    m = len(LOOKBACKS) + 1
    return {"prior_registry_entries": prior_count, "distinct_williams_variants": m,
            "one_sided_centered_session_bootstrap_p": p, "bonferroni_p": min(1.0, m * p)}


def build_report(path):
    registered = registration()
    bars, excluded = read_daily(path)
    indices = split_cohorts([{"day": b.date, "index": i} for i, b in enumerate(bars)])
    headline = summarize_arm(bars, indices, 2, include_trades=True)
    robustness = summarize_arm(bars, indices, 2, next_open=True, include_trades=True)
    sweep = [{k: v for k, v in headline.items() if k != "trades"}]
    sweep.extend(summarize_arm(bars, indices, n) for n in LOOKBACKS if n != 2)
    holdout = headline["cohorts"]["holdout"]["by_cost_bps_per_side"]["5"]
    return {
        "schema": "dt-williams-r-study-v1", "protocol_sha256": registered["protocol_sha256"],
        "frozen_rules_sha256": registered["frozen_rules_sha256"], "input": path.as_posix(),
        "input_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "corporate_action_adjustment": "unknown", "sessions_complete": len(bars),
        "sessions_excluded": excluded, "sleeve_usd": CAPITAL, "cost_bps_per_side": list(COSTS),
        "fee_usd_per_side_at_positive_bps": 1, "bootstrap_draws": DRAWS, "bootstrap_seed": 19,
        "accounting": registered["accounting"], "verdict": verdict(holdout),
        "multiple_testing": testing_disclosure([r["day"] for r in indices["holdout"]],
                                              headline["trades"], registered["prior_registry_entries"]),
        "headline": headline, "robustness": robustness, "appendix": sweep,
    }


def fmt(value, places=2):
    if value is None:
        return "—"
    if value == "infinity":
        return "∞"
    return f"{value:,.{places}f}"


def metric_table(arms, cohort):
    lines = [
        "| Arm | Cost/side (bps) | Trades | Win % | PF | Net $ | Mean bps/trade | "
        "95% CI $/session | In market % | Max DD $ | Worst trade $ | SPY return % (100% invested) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for label, arm in arms:
        c = arm["cohorts"][cohort]
        for bps, m in c["by_cost_bps_per_side"].items():
            lo, hi = m["mean_per_session_95ci"]
            cells = [label, bps, str(c["trades"]), fmt(m["win_rate_pct"], 1),
                     fmt(m["profit_factor"]), fmt(m["net_pnl"]), fmt(m["mean_net_bps_per_trade"]),
                     f"[{lo:,.3f}, {hi:,.3f}]", fmt(c["time_in_market_pct"], 1),
                     fmt(m["max_close_drawdown_usd"]), fmt(m["worst_trade_usd"]),
                     fmt(m["buy_hold_return_pct"])]
            lines.append("| " + " | ".join(cells) + " |")
    return lines


def sweep_note(arms, cohort):
    """Describe the two disputed metrics without choosing a replacement strategy."""
    cohorts = {arm["lookback"]: arm["cohorts"][cohort] for arm in arms}
    counts = [c["trades"] for c in cohorts.values()]
    notes = [f"At 5 bps plus $1 per side, each lookback closed {min(counts)}–{max(counts)} trades."]
    for metric, label in (("win_rate_pct", "win rate"), ("profit_factor", "profit factor")):
        values = {n: c["by_cost_bps_per_side"]["5"][metric] for n, c in cohorts.items()}
        scores = {n: float(v) for n, v in values.items() if v is not None}
        if not scores:
            continue
        winners = [n for n, score in scores.items() if score == max(scores.values())]
        if len(winners) == len(cohorts):
            which = "all lookbacks"
        elif len(winners) > 1 and winners[-1] - winners[0] + 1 == len(winners):
            which = f"N = {winners[0]}–{winners[-1]}"
        else:
            which = "N = " + ", ".join(map(str, winners))
        top = fmt(values[winners[0]]) + ("%" if metric == "win_rate_pct" else "")
        notes.append(f"The highest {label} was {top} at {which}.")
    return " ".join(notes)


def markdown(report):
    headline, robust = report["headline"], report["robustness"]
    hold = headline["cohorts"]["holdout"]["by_cost_bps_per_side"]["5"]
    alt = robust["cohorts"]["holdout"]["by_cost_bps_per_side"]["5"]
    lo, hi = hold["mean_per_session_95ci"]
    gate_note = ""
    if hold["profit_factor"] == "infinity" and lo == 0:
        gate_note = (" Every closed trade won, so PF has a zero loss denominator. "
                     "Bootstrap draws can miss every exit session, leaving the lower bound at zero.")
    lines = [
        "# Williams %R replication on SPY",
        "", f"**Verdict: {report['verdict']}.**",
        "", f"At 5 bps and $1 per side, the N = 2 signal-close arm closed "
        f"{headline['cohorts']['holdout']['trades']} holdout trades. Its win rate was "
        f"{fmt(hold['win_rate_pct'], 1)}% and its profit factor was {fmt(hold['profit_factor'])}. "
        f"Realized net P&L was ${fmt(hold['net_pnl'])}. The 95% session-bootstrap interval "
        f"for mean net P&L was [${lo:.3f}, ${hi:.3f}]. The registered rule requires PF > 1 "
        f"and a positive lower bound.{gate_note}",
        "", f"Entering at the next open produced a holdout win rate of {fmt(alt['win_rate_pct'], 1)}%, "
        f"PF {fmt(alt['profit_factor'])} and net P&L of ${fmt(alt['net_pnl'])} at the same costs. "
        f"Buying SPY at the first holdout open and selling at the final close returned "
        f"{fmt(hold['buy_hold_return_pct'])}% after costs with 100% exposure.",
        "", f"The frozen CSV supplied {report['sessions_complete']} complete sessions and "
        f"excluded {report['sessions_excluded']} incomplete sessions. Corporate-action adjustment: "
        "**unknown**. Ex-dividend drops can affect the indicator if the input is unadjusted. "
        "The benchmark uses the same price series without a separate dividend credit. "
        "This window tests the published rules on SPY shares from March 2024 to March 2026. "
        "The inception-era claims cover a different history. [Registered protocol](../../WILLIAMS_R_SPEC.md)",
        "", "## N = 2 results",
        "", "Close entry uses the final signal price as its assumed fill. Next-open entry uses "
        "the following complete session’s opening price. Positive cost levels include $1 on each side. "
        "Net dollars sum completed trades. PF divides the sum of winning trade P&L by the "
        "absolute sum of losing trade P&L under the indicated costs.",
        "", "Each trade starts with $5,000 including buy costs. Bps are arithmetic net returns "
        "on that fixed budget. The 2,000-draw session bootstrap assigns round trips to exit "
        "dates and zeros to other complete sessions. This matches the lab convention and can "
        "understate uncertainty if returns cluster across sessions.",
        "", "Positions carry across calendar splits. Exposure counts an overnight holding or "
        "a position held during the session. Drawdown is the largest peak-to-trough decline "
        "on daily close marks, including open inventory and paid costs. Intraday losses can be larger. "
        "The following tables show the buy-and-hold return over each cohort’s first open to final close.",
    ]
    arms = [("Signal close", headline), ("Next open", robust)]
    for cohort, c in headline["cohorts"].items():
        lines.extend(["", f"### {cohort.capitalize()} · {c['first']} to {c['last']} "
                      f"({c['sessions']} sessions)", "", *metric_table(arms, cohort)])
        for label, arm in arms:
            summary = arm["cohorts"][cohort]
            position = summary["position_at_end"]
            ending = f"long from {position['entry_date']}" if position else "flat"
            if summary["pending_next_open_at_end"]:
                ending += ", next-open entry pending"
            marked = summary["by_cost_bps_per_side"]["5"]["marked_pnl_usd"]
            lines.extend(["", f"{label} ended {ending}. At 5 bps, the change in marked equity was "
                          f"${fmt(marked)}. The worst held overnight gap was "
                          f"{fmt(summary['worst_held_overnight_gap_pct'])}%."])
    testing = report["multiple_testing"]
    lines.extend([
        "", "## Registry and selection effect",
        "", f"{testing['prior_registry_entries']} studies and diagnostics preceded this registration. "
        f"The Williams family contains {testing['distinct_williams_variants']} distinct variants "
        "(24 close-entry lookbacks and one next-open comparison). For the registered headline "
        f"holdout mean at 5 bps, the one-sided, zero-centered session bootstrap gives "
        f"p = {testing['one_sided_centered_session_bootstrap_p']:.4f} and "
        f"Bonferroni-adjusted p = {testing['bonferroni_p']:.4f}. "
        "Only the pre-committed N = 2 signal-close arm determines the verdict.",
        "", "## Appendix · close-entry lookbacks 2–25",
        "", "Each row applies the same execution and accounting rules. The peak lookbacks below "
        "are retrospective observations for a future registration. Selecting one after comparing "
        "the rows would change the question tested.",
    ])
    appendix = [(str(arm["lookback"]), arm) for arm in report["appendix"]]
    for cohort in headline["cohorts"]:
        lines.extend(["", f"### {cohort.capitalize()} sweep", "",
                      sweep_note(report["appendix"], cohort), "", *metric_table(appendix, cohort)])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    parser.add_argument("--out", type=Path, default=Path("results/research/williams_r_study.json"))
    args = parser.parse_args()
    report = build_report(args.csv)
    outputs = [(args.out, json.dumps(report, indent=2, allow_nan=False) + "\n"),
               (args.out.with_suffix(".md"), markdown(report))]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for path, content in outputs:
        path.write_text(content, encoding="utf-8", newline="\n")
    print(report["verdict"])


if __name__ == "__main__":
    main()
