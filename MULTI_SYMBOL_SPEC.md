# Multi-symbol ORB extension — spec

Status: draft for review. Research only. This spec does not modify the
running forward cohort (`forward_protocol.json`, started 2026-11-24,
review 2027-04-01) or the frozen paper arms. It defines a new historical
study; any forward use needs its own protocol and future start date.

## Purpose

The frozen SPY opening-range breakout study is statistically thin:
291 trades over 498 sessions, 28 trades in the 2026 holdout, and a
session-bootstrap interval that spans zero partly because n is small.
This extension runs the identical rule over a point-in-time universe of
liquid US equities to multiply the number of independent trades, so the
same analysis can distinguish "no edge" from "not enough data."

## Non-goals

- No change to the rule, exits, sizing, or cost model of the SPY study.
- No options. This is the share replay only, like `spy_orb.py`.
- No live or paper orders. Historical research output only.
- No per-symbol rule tuning. One frozen rule for every symbol.

## The frozen rule (unchanged, from `spy_orb.py`)

- First 15-minute range; first completed 5-minute close above the range
  high between 09:50 and 11:00 ET; enter at the next minute's open.
- Stop at range midpoint; target 1R from the actual modeled entry;
  stop wins an intraminute tie; a gap through the stop fills at the
  worse open; flat at 15:55 ET.
- One long position per symbol per day; no overnight positions.
- Only complete 390-minute regular sessions.

Acceptance gate: the generalized engine, run on SPY alone, must
reproduce `results/spy_orb.json` exactly (every cohort, every cost
scenario) before any universe run is accepted.

## Universe definition (point-in-time, criteria-based)

External index membership history is rejected as the primary source:
it is hard to reproduce and easy to get subtly wrong. Membership is
instead computed from the bars themselves, using only data available
before the session being traded.

A symbol is eligible for session D when, over the 60 completed sessions
before D:

- it has at least 55 complete 390-minute sessions, and
- its median daily dollar volume is at least $20M, and
- its median close is at least $10, and
- it is not in its first 60 sessions after its first bar in the data
  (IPO seasoning, point-in-time by construction).

Eligibility is recomputed per session from trailing data only. The
criteria and thresholds are frozen in the study protocol before the
holdout is evaluated, and the per-session membership lists are written
to the study output so the universe is auditable after the fact.

Expected size: roughly 300–600 eligible names per session from a
full-market minute-bar dataset. The study may cap the universe at the
top 100 by trailing median dollar volume to bound compute; the cap is
part of the frozen criteria, not a post-hoc selection.

## Data

- One CSV per symbol in the vendor schema used by `read_days`
  (`iminu,idte,itick,pcls,phgh,plow,popn,pvol`), stored under
  `data/universe/<SYMBOL>_1min.csv`.
- One manifest, `data/universe/manifest.json`: per symbol, the source,
  the corporate-action adjustment policy of that source, first and last
  bar, row count, and a content hash. The hash is computed over parsed
  rows (timestamps and OHLCV values), not raw file bytes, so it is
  stable across Windows and Linux line endings.
- Adjustment policy must be uniform across symbols and stated in the
  manifest. Mixing adjusted and unadjusted series invalidates the run.
- Session calendar: SPY's complete sessions are the reference
  calendar. A symbol trades a session only when it has a complete
  390-minute day on a reference-calendar date. Exchange holidays and
  early closes are therefore handled by the existing completeness
  rule, not by a separate calendar file.

## Engine changes

- Generalize `spy_orb.py` rather than forking it: `read_days`,
  `signal`, `exit_trade`, and `price_pnl` already take bars, not SPY
  specifics. Add a symbol loop in `run` and a per-symbol results
  record with the same fields as the SPY output.
- The SPY regression gate above runs in the test suite: same input,
  same output JSON, byte-identical summaries.
- Capital model: independent per-symbol sleeves. Each symbol gets the
  same frozen $5,000 sleeve, $50 maximum planned loss, and cost
  scenarios as the SPY study. A shared-capital portfolio is explicitly
  out of scope for this study: it introduces fill-priority and
  path-dependence effects that confound the per-rule question this
  study asks ("does the rule have an edge per trade?"), and it can be
  layered on later from the per-trade records.

## Statistics

- Report per symbol: sessions, trades, P&L at 0 / 5 / 10 / 20 bps plus
  $1 per side, win rate, mean P&L per trade.
- Report pooled results two ways:
  - the existing session bootstrap over symbol-days (for comparability
    with the SPY report), and
  - a date-clustered bootstrap: resample trading dates, taking every
    symbol's result on a sampled date together. Same-date trades share
    market-wide moves and are not independent; the clustered interval
    is the headline number.
- Report the effective sample size next to the raw trade count so the
  correlation discount is visible, not buried.
- Report the distribution across symbols: how many symbols are net
  positive after the 5 bps + $1 scenario. A pooled positive driven by
  two of 100 symbols is a different claim from a broad positive, and
  the report must make that obvious.
- Splits stay chronological and identical for every symbol:
  train 2024, validation 2025, holdout 2026-01-01 onward. A symbol with
  no data in a window simply contributes nothing to that window.

## Costs

- Same scenarios as the SPY study (0 / 5 / 10 / 20 bps per side, $1
  per side at 5 bps and above), applied per symbol.
- Optional tiering by trailing dollar-volume bucket is allowed only if
  the tiers are frozen in the protocol before the holdout runs.
  Assumed costs stay labeled as assumptions, as in the SPY report.

## Outputs

- `results/research/multi_symbol_orb.json`: protocol (criteria,
  thresholds, cost scenarios, splits), manifest hash, per-symbol
  records, pooled and date-clustered summaries, per-session membership
  counts.
- A short markdown summary beside it, in the format of the existing
  research summaries: cohorts, headline intervals, and the
  across-symbol distribution.

## Tests

- SPY regression: generalized engine on SPY reproduces
  `results/spy_orb.json` exactly.
- Universe builder: a synthetic symbol with a volume spike must not
  become eligible until 60 trailing sessions have passed; membership
  for a session must not change when later data is appended
  (no-lookahead test).
- Calendar alignment: a symbol missing a reference session contributes
  no trade that date; an incomplete symbol day is excluded, not
  repaired.
- Manifest: content hash is identical for LF and CRLF copies of the
  same CSV.

## Risks and open decisions

- Data cost and quality: full-market 1-minute history with a uniform
  adjustment policy is the main procurement decision (for example
  Alpaca SIP or Polygon). The study is only as good as this choice;
  the SPY CSV's unverified adjustment is the cautionary example.
- Correlation: even 5,000 trades may be worth far fewer independent
  bets. The clustered bootstrap decides; if the clustered interval
  still spans zero, the honest conclusion is that this rule family
  needs a different source of edge, not more symbols.
- Universe cap: top 100 by dollar volume bounds compute but tilts the
  study toward mega-caps. Decide the cap in the protocol, with the
  reason recorded.
- This study multiplies trades for one rule. It does not test whether
  conditioning (volatility regime, gap size, sector) helps; those are
  separate studies under the study registry, each with its own
  protocol.

## Phases

1. Universe builder and manifest, with the no-lookahead test.
2. Engine generalization, gated on the SPY regression test.
3. Historical run and report on the frozen criteria.
4. Only if the holdout's date-clustered interval clears zero after
   costs: draft a separate forward protocol. No changes to the
   running 2026-11-24 cohort either way.
