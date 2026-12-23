# Study registry

Any future claim of an edge must disclose the number of prior studies and
all hypotheses and variants inspected in the relevant family, including the
current claim. Report the raw p-value, family size m, and a multiple-testing
adjustment at least as conservative as Bonferroni, p_adj = min(1, m × p).
A registry row can cover many tests. Descriptive diagnostics and repeated
reports of one experiment should be identified explicitly. Historical
significance cannot promote a strategy.

26 registered studies and diagnostics. Dates without a run timestamp use the first artifact or protocol commit.

| Study | Date | Hypothesis | Data window | Cost basis | Headline result | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| [spy-orb](../results/spy_orb.json) | 2026-11-22 | Does the frozen long share breakout cover costs? | 2024-03-11 to 2026-03-13 | Assumed 0/5/10/20 bps per side, $1/side at nonzero bps | 498 sessions. Holdout 28 trades, +$118.04 gross, −$72.57 at 5 bps. | No demonstrated after-cost edge. |
| [nn-direction](../results/nn_spy_validation.json) | 2026-11-22 | Can a 60-minute MLP improve direction on selected breakouts? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Selected 16/48, model and ORB each correct on 7. | No directional improvement. |
| [nn-sweep](../results/nn_horizon_threshold_sweep.md) | 2026-11-22 | Does a 30/60-minute horizon or 5/10-bps band improve direction? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Across four settings, no model beat ORB on its own selections. | Exploratory, inspected holdout. |
| [nn-target](../results/nn_target_eval.json) | 2026-11-22 | Does a price target filter improve the frozen neural decisions? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | 6/48 selected, both directions correct on 4, 5 targets touched. | OHLC touches establish no fills. |
| [breakout-benchmark](../results/breakout_benchmark.json) | 2026-11-22 | Can first-breakout logistic/ridge or MLP beat ORB direction? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Logistic correct on 4/7 versus ORB 5/7. MLP selected zero. | No promotable challenger. |
| [orb-variants](../results/spy_orb_variants.json) | 2026-11-23 | Do re-entry or additional windows improve the share replay? | 2024-03-11 to 2026-03-13 | Assumed 0/5/10/20 bps per side, $1/side at nonzero bps | Holdout at 5 bps: frozen −$72.57, four alternatives −$58.45 to −$292.91. | All five lost money under that assumption. |
| [profitability-tournament](../profitability_protocol.json) | 2026-11-25 | Can directional models beat the ORB after costs on identical opportunities? | 2024-03-11 to 2026-03-13 | Assumed 10 bps round trip on underlying | Protocol and implementation committed. No numeric tournament report in the base revision. | After-cost option edge unestablished. |
| [gap-v1](https://github.com/sudoname/dt/blob/72d6b3e/results/research/gap_study.json) | 2026-11-25 | Does aligning ORB with the overnight gap improve results? | 2024-03-12 to 2026-03-13 | Assumed 10 bps round trip on underlying | Holdout unfiltered −174.82 bps total, aligned-only −195.98. | Filter did not improve holdout. |
| [gap-v2](https://github.com/sudoname/dt/blob/8d10216/results/research/gap_study.json) | 2026-11-25 | Do observed premarket features improve the breakout forecast? | 2024-03-12 to 2026-03-13 | Assumed 10 bps round trip on underlying | 484 matched sessions. Holdout logistic total −79.38 to −71.80 bps, LightGBM −3.11 to −105.29. | No consistent after-cost benefit. |
| [gap-v3](https://github.com/sudoname/dt/blob/30fbbd8/results/research/gap_study.json) | 2026-11-25 | Do prior-close SMA20/50 regime features improve selection? | 2024-05-21 to 2026-03-13 (439 SMA-ready breakouts) | Assumed 10 bps round trip on underlying | SMA logistic +29.79 bps total on 10/48 selections, lower bound −2.26 bps/session. | No established edge. |
| [exit-vol](../results/research/exit_vol_study.json) | 2026-11-25 | Can a stop, target or holding horizon overcome costs? | 2024-03-11 to 2026-03-13 | Assumed 10 bps round trip on underlying | None of 150 policies cleared cost in both train and validation. | No selected policy to score on holdout. |
| [execution-autopsy](../results/research/empirical_costs.json) | 2026-11-25 | How much of option paper P&L comes from spreads and fill slippage? | 2026-11-23 to 2026-11-25 | Indicative spreads and simulated paper fills | 9,785 quotes, median full spread 0.922% of mid. Two paper round trips observed. | Descriptive evidence only. |
| [short-premium](../results/research/short_premium_study.json) | 2026-11-25 | Does a defined-risk short straddle at the break earn a premium? | 2024-03-11 to 2026-03-13 | Bachelier with zero VRP, assumed 1% spread charge | 100-bps wings, mean +7.41/+9.93/+23.28 underlying bps on train/validation/holdout. | Conditional on modeled premium. |
| [empirical-costs](../results/research/empirical_costs.json) | 2026-11-29 | Can observed execution costs support an after-cost share replay? | 2024-03-11 to 2026-03-13 replay; 2026-11-23 to 2026-11-25 option evidence | Prior share fills required, original assumptions retained | No qualifying historical share observations. Two option paper round trips have a different cost basis. | Insufficient empirical share costs. |
| [short-premium-quotes](../results/research/short_premium_study.json) | 2026-11-29 | Does the ATM short straddle retain premium after observed bid/ask closeout? | 2024-03-11 to 2026-03-13 historical breakouts | Sell bids and buy closing asks, before commissions | Zero complete captured pairs on 485 historical breakout dates. | Measured edge unresolved. |
| [spy-source-check](../results/research/spy_source_check.json) | 2026-11-29 | Do opening and closing half-hour bars agree with a second published source? | 24 sampled sessions across 2024-03-11 to 2026-03-13 | Data quality check, no execution costs | 178/192 exact OHLC matches, 187/192 within one cent, maximum difference $0.057. | Sample corroborated; adjustment provenance unresolved. |
| [multi-symbol-orb](https://github.com/sudoname/dt/blob/53399ce/results/research/multi_symbol_orb.json) | 2026-11-29 | Does the frozen ORB show positive date-clustered after-cost returns across eligible names? | 2024-03-11 to 2026-03-13, trailing 60-session lookback | Assumed 0/5/10/20 bps per side, $1/side at positive bps | SPY-only holdout: 28 trades, −$72.57 at 5 bps, 95% clustered interval [−$4.014, +$0.968] per eligible symbol-session. | No demonstrated positive edge. Cross-symbol breadth untested. |
| [spy-source-check-sip](../results/research/spy_sip_source_check.json) | 2026-11-29 | Do the previously sampled opening and closing half-hours match raw Alpaca SIP? | Same 24 sessions, eight per year, 2024-03-11 to 2026-03-13 | Data quality check, no execution costs | 188/192 OHLC values matched exactly and 191/192 were within one cent. The largest difference was +$0.057 in the frozen CSV. | Second reference for the original diagnostic. Frozen CSV adjustment lineage remains unverified. |
| [multi-symbol-orb-sip-basket](../results/research/multi_symbol_orb.json) | 2026-11-29 | Does the same frozen ORB cover assumed costs across the six requested names plus SPY? | 2024-03-11 to 2026-03-13. Holdout from 2026-01-01, with 49 complete sessions. | Assumed 0/5/10/20 bps per side, $1/side at positive bps | Holdout 122 trades across 245 tradable symbol-days. +$369.67 before costs, −$411.13 at 5 bps. Date-clustered 95% interval [−$4.533, +$1.218] per symbol-day. Zero of five eligible symbols profitable at 5 bps. | Seven-name rerun of the registered ORB. No demonstrated after-cost edge in the basket. |
| [orb-relative-volume-sip](../results/research/orb_relative_volume.json) | 2026-11-29 | Does above-normal cumulative volume improve net dollars per tradable symbol-day for the frozen basket? | 2024-03-11 to 2026-03-13, same chronological splits as the published basket | SIP quote marks with assumed $1/side and separate frozen cost scenarios | Holdout kept 64/122 trades. Under assumed 5 bps and $1 per side, net was −$271.32 versus −$411.13 baseline. Paired difference +$0.57 per symbol-day, 95% interval [−$1.063, +$2.516]. | No demonstrated improvement in holdout trade quality. SIP equity quote evidence pending. |
| [williams-r](../results/research/williams_r_study.md) | 2026-11-30 | the published Williams %R rules show a positive after-cost edge on SPY, 2024–2026, at the pre-committed 2-day lookback | 2024-03-11 to 2026-03-13. Train 2024, validation 2025, holdout from 2026-01-01. | $5,000 fixed sleeve, fractional shares. 0 / 5 / 10 bps per side plus $1 per side at positive levels. | N = 2 signal-close holdout, 3 closed trades. At 5 bps and $1 per side: 100% wins, infinite profit factor (zero losses), +$115.48, 95% interval [$0.000, $5.412] per session. | not supported in this window |
| [williams-r-option-capture](../results/research/williams_r_capture.md) | 2026-11-30 | Do 0.90-delta calls capture at least 80% of a matched stock rebound after costs and have positive net expectancy across all opportunities? | 2024-03-11 through 2026-03-13, separate SPY / AAPL / NVDA cohorts | $5,000 sleeve. Shares 5 bps and $1 per side. One call at ask to bid plus $1 per contract per side. | Matched holdout share P&L at 5 bps + $1 per side: SPY +$94.45 (3 trades), AAPL −$24.81 (5), NVDA +$80.54 (5). No historical call quote pairs for these 13 trades. | Option upside capture and all-signal expectancy unresolved. |
| [spy-intraday-bands](../results/research/intraday_bands.md) | 2026-12-01 | Do fixed ATR or time-of-day noise bands yield positive SPY share expectancy with identical VWAP exits? | 2024-03-11 to 2026-03-13. Train 2024, validation 2025, holdout 49 eligible sessions in 2026. | $5,000 fixed notional. 0/5/10/20 bps per side, $1 per side at positive bps. | Holdout at 5 bps per side plus commissions: fixed ATR −$572.81 (77 trades), time-of-day −$524.97 (60). Paired advantage +$0.98/session, 95% interval [−$5.31, +$7.22]. | Both lost money before costs in the holdout. No demonstrated positive expectancy or reliable difference. |
| [triple-rsi-discrepancy](../results/research/triple_rsi_discrepancy.md) | 2026-12-12 | Does a 0.90-delta call priced end to end from captured chain NBBO agree in sign with its matched Triple RSI underlying proxy trade on every completed SPY opportunity? | 2024-03-11 through 2026-03-13, SPY daily sessions | $5,000 sleeve. Proxy 5 bps and $1 per side. One call at ask to bid plus $1 per contract per side. | 498 sessions, 5 Triple RSI opportunities (4 completed proxy trades, 1 open at cutoff). 0 of 14 required chain snapshots present; no matched pairs. | Sign comparison unresolved; every required chain snapshot is missing. |
| [patternexit-945-orb](../results/research/patternexit_945_orb_study.md) | 2026-12-23 | The published Pattern Exit 9:45 ORB rules show a positive after-cost edge on SPY, 2024–2026, at the frozen 2R target. | 2024-03-11 through 2026-03-13 | $50 planned risk, 0/5/10/20 bps plus $1 per side at positive rates | 49 holdout trades, +$5.83 net at 5 bps plus fees. Mean session 95% CI [−$15.22, +$15.27]. Adjusted p = 1. | not supported in this window |
| [filtered-945-orb](ORB_945_FILTERED_SPEC.md) | 2026-12-23 | Fixed combined 1.5R candidate positive after costs and beats both baselines on fresh chronological SPY data. | 2024-03-11 through 2026-03-13 historical calibration / spent; fresh >=2026-03-16 | 0/5/10/20 bps per side plus $1/side at positive rates; $50 planned risk, $10,000 notional ceiling | Preregistered before replay. | pending_fresh_holdout |

## Registration for williams-r

Prior registry entries: 20

Protocol SHA-256: `54a322ae748675be721d96e25b45162607947c3b3d80b41f1d5ea5123955a17e`

Frozen rules SHA-256: `d993004b8548b4f5b7aa6f88bd703769e8e83c368e6854d66a1ce436081157fd`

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

### Replay accounting fixed before the run

- Carry indicator and positions through cohort boundaries. Attribute the full round trip to its exit session for trade metrics and the session bootstrap (2,000 draws, seed 19, zero on other sessions). Keep any unfinished trade open and mark it at the last observed close.
- Count sessions with overnight or intraday exposure, including exit sessions and next-open fills. A new close fill starts exposure in the following session. Measure peak-to-trough drawdown on daily close marks, including entry costs and paid exit costs, starting from the previous close at a cohort boundary.
- Spend $5,000 inclusive of entry friction per trade at each scenario. Mean net bps is net dollars per trade divided by $5,000 times 10,000. Compare with one buy at the first complete open and one sale at the last complete close in each cohort, at the same costs.
- A next-open fill may exit at that session’s close. A zero-range indicator is undefined. Suppress a fresh signal on every exit day.
- For registry disclosure use a one-sided, zero-centered session bootstrap test of the headline holdout mean, add-one p-value, and Bonferroni across the 25 distinct Williams %R variants (24 close entries and one next-open entry). The protocol’s two-part verdict remains fixed.

## Registration for patternexit-945-orb

**Holdout quarantine:** 2026-01-01 through 2026-03-13 (49 complete sessions) is **spent / in-sample** for all future ORB variants. It may be replayed only as historical calibration, never as independent holdout evidence.

Prior registry entries: 24

Protocol SHA-256: `b67ae0495292d0242bfc8b1ab87923d97edaa6a7a65d35ac498db0bcf9da27d7`

Frozen rules SHA-256: `409a1519e9b7b0f7943dc431d56ecd0974cf8be1f1fb4dfd665e1d8ef55b3582`

(frozen)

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
Amendments supersede draft. Last decision 15:50 ET (index 380), first 09:50. Skip first signal with nonpositive signed risk, never retry. Same-close exits start next minute. At 15:55 use open only. R denominator is actual planned shares × stop distance. Flag notional above $5,000 without capping. Assume borrow available, no borrow fees or short restrictions.

Follow studies/PATTERNEXIT_945_ORB_SPEC.md including unchanged three-way verdict on 5 bps + $1 headline only. Reused holdout. Train, validation, development, holdout and all. Next-open 2R vs archived cash-capped ORB. Same-close 2R robustness, long/short subsets, 1R/3R appendix and matched control descriptive only. No deployment. Independent unseen confirmation, feasibility, positive paired advantage vs both controls and adjusted significance required for further consideration.

### Replay accounting fixed before the run

- Seed 19, 2000 percentile draws for session dollars (zeros included), trade R and dollar PF at 5 bps, IID and circular five-session blocks. One-sided centered IID bootstrap add-one p, Bonferroni 24 prior rows + seven current views = 31, alpha .05. Registry-level adjustment does not cover unknown within-row historical searches.
- Seed 945, 2000 paths sampling uniformly with replacement per headline trade date and direction from valid 5-minute grid opens 09:50–15:50, including actual entry. Same opposite edge, sizing, 2R, exits and costs. Compare mean path, empirical percentiles and paired daily differences. Conditional timing diagnostic only, direction uses hindsight.
- Fixed $5000 return denominator, session-close realized drawdown and peak recovery in sessions. Width below $1, $1 to below $2, $2+, ET entry hour and calendar breakdowns observational. Reject malformed timestamps and exclude incomplete, duplicate or invalid OHLC sessions.

## Registration for filtered-945-orb (Study 10 / PR #10)

Prior registry entries: 25

Protocol SHA-256: `ed7f25ace985ca41dc96570f60ce88e035b6d5620615863a42ba18513069274b`

Frozen rules and analysis plan: [ORB_945_FILTERED_SPEC.md](ORB_945_FILTERED_SPEC.md).
Historical calibration is spent; only Arm 4 on independently verified fresh dates >= 2026-03-16 through its 40th traded session can be eligible. Bonferroni m = 32.
