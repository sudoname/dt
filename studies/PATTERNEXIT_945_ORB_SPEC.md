# Pattern Exit 9:45 ORB variant study — spec

Status: draft for review. Research only. This spec registers a new
historical study replicating a published strategy under this lab's
rules. It does not modify the running forward cohort
(`forward_protocol.json`), the frozen ORB study (`spy_orb.py`), or
any paper arm. Register the study before running anything.

## Source claim under test

Pattern Exit (@patternexit, Instagram/Facebook post 2026-12-13)
claims a rule it calls "Don't touch the NASDAQ before 9:45":
box the highest high and lowest low of the first 15 minutes
(three 5-minute candles, 09:30–09:45 ET); if price closes above
the box high, buy; if it closes below the box low, sell. Stop at
the opposite side of the box; profit target twice the stop
distance (2R). Claimed backtest on "the last three years of
NASDAQ data": 754 trades (~one per day), 38% win rate, yearly
returns +38% / +26% / −7%, passed 2 of 3 FTMO prop-firm
challenges, and — stated by the source — it failed on Gold,
EUR, GBP and JPY, working only on NASDAQ and S&P 500.

Gross expectancy at the claimed numbers is 0.38 × 2R − 0.62 × 1R
= +0.14R per trade before costs. The source's cost model, price
source, instrument (index CFD vs futures vs ETF), entry fill
convention, and position sizing are undisclosed; "trading costs
included" is a claim on their site, not a specification.
Commenters on the post already dispute the backtest.

This study does not attempt to reproduce their three-year NASDAQ
figures: the lab's intraday data is SPY 1-minute,
2024-03-11 to 2026-03-13 — and S&P 500 is one of the two markets
the source says the rule works on. It tests whether the rules,
frozen exactly as published, show an edge on SPY in this window
under this lab's cost, split, and reporting discipline.

Relationship to the frozen ORB study: same 15-minute opening
range, three changes — both directions instead of long-only,
stop at the opposite range edge instead of the range midpoint,
2R target instead of 1R. The frozen study lost after 5 bps
costs in development and holdout; this variant must clear the
same bar, and its wider stop means each 1R is larger, so cost
per R is smaller — that arithmetic is part of what is being
tested, not assumed.

## The published rules (frozen)

- Opening range: high/low of 09:30–09:44 ET inclusive (the
  first 15 one-minute bars; equivalent to the source's three
  5-minute candles).
- Signal: the first completed 5-minute close after 09:45 ET
  that closes strictly above the range high (long) or strictly
  below the range low (short). Signal window ends 15:55 ET;
  no signal, no trade. One trade per session maximum; the
  first signal in either direction is the trade.
- Entry: open of the next 1-minute bar after the signal close.
  (The source does not state its fill convention; next-bar open
  is this lab's convention from `spy_orb.py` and avoids
  assuming a fill at the signal close.)
- Stop: opposite range edge (range low for longs, range high
  for shorts). Risk R = |entry − stop|.
- Target: entry ± 2R.
- Exit resolution on 1-minute bars from entry: if a bar's range
  touches both stop and target, the stop wins (lab convention).
  A gap through the stop fills at the worse of stop or bar
  open; a gap through the target fills at the target (no
  windfall assumed).
- Flat by 15:55 ET: any open position exits at the 15:55 bar
  open if neither stop nor target was hit. (The source does
  not state an end-of-day rule; intraday flat is the only
  reading consistent with a prop-challenge day rule and with
  this lab's other intraday studies. Frozen here, disclosed.)
- No re-entry after exit, no pyramiding, no trailing stop, no
  filters — the published rules have none.

Judgment calls frozen here because the source does not specify
them: next-bar-open entry, 15:55 flat, stop-wins ties,
one trade per session, signal window to 15:55 (the source's
754 trades in ~3 years ≈ one per session implies a signal is
taken whenever it occurs, not only in the first hour — unlike
the frozen ORB's 09:50–11:00 window; that difference is
deliberate and reported).

## Arms

- Headline arm: rules exactly as above on SPY. The only arm
  eligible for a headline verdict.
- Direction split (reported, not selectable): long trades and
  short trades broken out separately within the headline arm,
  because the frozen long-only ORB is the comparison set.
- Robustness arm: entry at the signal 5-minute close instead
  of next-bar open (the generous fill the source may have
  used). Reported beside the headline arm, never substituted.
- Quarantined appendix (observation only): target 1R and 3R
  with all else frozen, to expose how much of any result is
  the 2R choice. No appendix arm may be described as "the
  result."
- QQQ arm: NOT run under this spec. The lab has no QQQ
  1-minute data locally and no Alpaca credentials on this host;
  a NASDAQ-proxy arm requires a data pull and its own
  registration amendment. The source claims S&P 500 works, so
  SPY is a fair test of the claim as stated.

## Data

- `data/spy_1min.csv`, complete 390-minute sessions only, as
  in `spy_orb.py`. Window 2024-03-11 to 2026-03-13.
- Unadjusted prices (README). Intraday rule; dividend
  ex-dates shift the whole session's levels and do not create
  false range breaks within a session. State the adjustment
  status in the report regardless.
- Splits: train 2024, validation 2025, holdout
  2026-01-01 to 2026-03-13, chronological, identical to the
  other studies. No parameter is fit on any split; the splits
  exist to show stability, and the verdict reads the holdout.

## Costs and sizing

- Capital $5,000; max planned loss $50 per trade (1% risk,
  matching both the source's prop-challenge framing and this
  lab's convention). Shares = floor(50 / R), minimum 1 share;
  sessions where R is so wide that 1 share risks more than
  $50 are still traded at 1 share and flagged, not skipped —
  skipping them would be a filter the source does not state.
- Cost scenarios: 0 / 5 / 10 / 20 bps per side plus $1 per
  side at positive bps levels, matching the lab's convention.
  The verdict reads the 5 bps + $1 scenario.
- Report P&L in dollars and in R multiples. R is the unit the
  claim is made in (+0.14R/trade gross); dollars are the unit
  the account lives in.

## Metrics (per arm, per cohort)

- Sessions, signals, trades, long/short split, win rate —
  always beside average win and average loss in R, never win
  rate alone.
- Net P&L and mean R per trade at each cost scenario;
  profit factor at 5 bps + $1.
- Session bootstrap (2,000 draws) 95% interval for mean net
  P&L and for mean R, as in `spy_orb.py`.
- Exit mix: percent target / stop / 15:55 flat. (A 2R target
  with a wide stop should show many flat exits; if it does
  not, the implementation is suspect.)
- Maximum drawdown of the dollar equity curve, worst single
  trade, longest losing streak — the prop-challenge character
  of the rule (5% daily / 10% total loss limits) makes the
  streak a headline number, not a footnote.
- Comparison set printed beside every cohort: the frozen
  long-only ORB result for the same cohort and cost scenario.
  A variant that cannot beat the rule it modifies has not
  shown anything.

## Reporting and registry

- Register before running: add the study to
  `studies/REGISTRY.md` and `studies/index.json` with the
  hypothesis ("the published Pattern Exit 9:45 ORB rules show
  a positive after-cost edge on SPY, 2024–2026, at the frozen
  2R target"), the frozen rules hash, and the analysis plan
  from this spec.
- Output: `results/research/patternexit_945_orb_study.json`
  and a markdown summary in the format of the existing
  research summaries.
- Verdict language fixed in advance: the claim is "supported
  in this window" only if the headline arm's holdout net P&L
  is positive after 5 bps + $1 AND its bootstrap interval for
  mean net P&L clears zero. Otherwise "not supported in this
  window" — a statement about SPY 2024–2026, not about the
  source's undisclosed NASDAQ backtest. If the holdout has
  fewer than 30 trades, the verdict is "underpowered in this
  window" regardless of sign.
- Multiple testing: the registry count of prior studies
  applies. The 1R/3R appendix and the direction split are
  observations for future registered studies, never this
  study's conclusion.
- The source's claimed yearly returns (+38/+26/−7%) are
  reported in the summary as claims beside the measured
  cohort returns, with the instrument and sizing differences
  stated. They are not a target to match.

## Tests

- Range construction: synthetic session with known first-15
  extremes; range high/low match hand computation.
- Signal: first 5-minute close outside the range in each
  direction; a close exactly at the edge is not a signal;
  signals before 09:45 are impossible by construction.
- No lookahead: appending later bars or sessions must not
  change any earlier signal, entry, or exit.
- Exit resolution: synthetic paths for target-first,
  stop-first, both-in-one-bar (stop wins), gap-through-stop
  (worse fill), gap-through-target (target fill), and
  15:55 flat.
- One-trade rule: a session with signals in both directions
  trades only the first.
- Sizing: share count from R matches floor(50/R) with the
  1-share floor and flag.

## Out of scope

- QQQ/NASDAQ data, futures, CFDs, prop-firm challenge
  simulation as a verdict (streak/drawdown are reported;
  challenge pass/fail is the source's framing, not this
  lab's bar).
- Filters (volume, volatility, news), trailing stops,
  re-entries, parameter optimization beyond the quarantined
  1R/3R appendix.
- Any paper or live trading. If the headline arm clears the
  verdict bar, the follow-up is a separate forward protocol —
  as with every study in this lab.
