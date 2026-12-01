# Williams %R mean-reversion study — spec

Status: draft for review. Research only. This spec registers a new
historical study replicating a published strategy under this lab's
rules. It does not modify the running forward cohort
(`forward_protocol.json`), the frozen ORB study, or any paper arm.
Register the study (Phase 1) before running anything.

## Source claim under test

Quantified Strategies (Instagram/X post, 2026-11-17) claims a
Williams %R strategy on SPY with an 81% win rate and a profit factor
of about 2.0, backtested from SPY's inception, best at a 2-day
lookback. A public replication of the same rules since 1993 reports
68% win rate at the 2-day lookback (best 75% across lookbacks) with
the profit factor of 2.0 intact.

This study does not attempt to reproduce the 1993–present figures:
the lab's data covers 2024-03-11 to 2026-03-13. It tests whether the
rules, frozen exactly as published, show an edge in this window under
this lab's cost, split, and reporting discipline — and it reports the
two disputed metrics (win rate, profit factor) for every lookback,
so the lookback selection effect is visible rather than hidden.

## The published rules (frozen)

Williams %R over lookback N sessions:

    %R = -100 * (highest high of last N sessions - close)
              / (highest high of last N sessions - lowest low of last N sessions)

- Entry: at the close of a session where %R < -90, buy at that close.
- Exit: at the close of the first later session where either
  today's close > yesterday's high, or %R closes above -30.
  Sell at that close.
- Long only. One position at a time. An entry signal while a position
  is open is ignored. No stop loss, no target, no pyramiding — the
  published rules have none, and adding any changes the strategy.
- Positions hold overnight and over weekends by design. Gap risk is
  inherent to the published rules and is reported, not repaired.

Judgment calls, frozen here because the source does not specify them:

- Entry at the signal close assumes a market-on-close order placed
  from a signal computed on that same close. This is the generous
  reading and matches the source's equity curve convention. A
  robustness arm (below) enters at the next session's open instead.
- If both exit conditions and a same-day entry condition coincide,
  the exit is processed first; no same-day re-entry.

## Arms

- Headline arm: N = 2, entry at signal close. This is the published
  claim and the only arm eligible for a headline verdict.
- Full sweep: every N from 2 to 25, same rules, reported in an
  appendix table. No arm other than N = 2 may be described as "the
  result"; the sweep exists to expose the selection effect.
- Robustness arm: N = 2, entry at the next session's open, exits
  unchanged (evaluated at closes, filled at that close). Reported
  beside the headline arm, never substituted for it.

## Data

- Daily bars derived from `data/spy_1min.csv`: for each complete
  390-minute session, open = first bar open, high/low = extremes,
  close = last bar close. Incomplete sessions are excluded, as in
  `spy_orb.py`.
- The CSV's corporate-action adjustment is unverified (see README).
  SPY had no split in this window, but it pays dividends: if the
  series is unadjusted, ex-dividend drops can create false %R
  extremes. State in the report which adjustment the input carries,
  or "unknown" — do not silently assume.
- Splits: train 2024, validation 2025, holdout 2026-01-01 to
  2026-03-13, chronological, identical to the other studies.
  Sessions before 2024-03-11 do not exist in the data; the first
  N sessions of the window are warm-up for the indicator and produce
  no signals.

## Costs and sizing

- Report per-trade returns in basis points (as in the exit/vol
  study) and a fixed-capital dollar replay: $5,000 sleeve, fully
  invested per trade, no leverage, fractional shares allowed so the
  replay is capital-path independent across arms.
- Cost scenarios: 0 / 5 / 10 bps per side plus $1 per side at
  positive bps levels, matching the lab's convention. Daily-bar
  turnover is low; the report must still show the after-cost column,
  because the source claim states no costs at all.

## Metrics (per arm, per cohort)

- Trades, win rate, profit factor (gross profits / gross losses) —
  the two disputed metrics, always together, never win rate alone.
- Net P&L and mean bps per trade at each cost scenario.
- Session bootstrap (2,000 draws) 95% interval for mean net P&L,
  as in `spy_orb.py`.
- Time in market: percent of sessions holding a position.
- Maximum drawdown of the sleeve replay, and the worst single trade
  (the no-stop tail is part of the strategy's character).
- Benchmark: buy-and-hold SPY over the identical window — total
  return and time in market 100% — printed beside every cohort
  summary. An equity curve without this comparison is not a result.

## Reporting and registry

- Register before running: add the study to `studies/REGISTRY.md`
  and `studies/index.json` with the hypothesis ("the published
  Williams %R rules show a positive after-cost edge on SPY,
  2024–2026, at the pre-committed 2-day lookback"), the frozen rules
  hash, and the analysis plan from this spec.
- Output: `results/research/williams_r_study.json` and a markdown
  summary in the format of the existing research summaries.
- The verdict language is fixed in advance: the claim is "supported
  in this window" only if the headline arm's holdout profit factor
  exceeds 1.0 after the 5 bps + $1 scenario AND its bootstrap
  interval for mean net P&L clears zero. Otherwise the verdict is
  "not supported in this window" — which is a statement about
  2024–2026, not about the source's 1993–present backtest.
- Multiple testing: the registry count of prior studies applies.
  The sweep's best lookback, if it differs from 2, is reported as an
  observation for a future registered study, never as this study's
  conclusion.

## Tests

- Indicator: %R computed on a hand-checked 5-session example matches
  the formula to 1e-9.
- No lookahead: the signal for session D uses only sessions up to
  and including D's close; appending later sessions must not change
  any earlier signal, entry, or exit.
- Rule fidelity: a synthetic price path exercising each exit
  condition separately, the ignored-signal-while-open rule, and the
  exit-before-re-entry rule.
- Derivation: daily bars derived from the minute CSV match a direct
  read of the first/last bars for a sample of sessions.

## Out of scope

- Intraday variants, other symbols, short positions, stop losses,
  and parameter optimization beyond the published 2–25 sweep.
- Any paper or live trading. If the headline arm clears the verdict
  bar, the follow-up is a separate forward protocol — as with every
  study in this lab.
