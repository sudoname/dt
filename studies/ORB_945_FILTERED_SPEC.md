# Study 10 — Filtered 9:45 ORB structural study

Status: preregistered; research only. Follow-up to PR #9 and
[PATTERNEXIT_945_ORB_SPEC.md](PATTERNEXIT_945_ORB_SPEC.md).
No changes to the frozen ORB, Pattern Exit runner, raw data, models,
forward protocol or any paper arm. No grid search or post-hoc tuning.

## Motivation and hypothesis

Study 9 showed that raw 9:45 ORB on SPY (+$793.20 gross -> +$5.83 net
in holdout; −$8,132.50 net full window) fails to establish an edge after
5 bps + $1/side costs. Structural explanations to test: (a) narrow ranges
inflate floor(50 / R) share counts relative to 10 bps round-trip slippage,
(b) late-session signals lack runway to reach 2R before the 15:55 ET flat
exit, and (c) counter-trend shorts bleed against upward SPY drift.
These explanations motivate fixed filters; their causal contribution is
not established by the previous replay.

Hypothesis: the fixed combined 1.5R candidate has positive after-cost
expectancy on a fresh chronological SPY holdout and outperforms both
the capped 2R baseline and frozen long-only ORB.

## Shared execution invariants

- Instrument: data/spy_1min.csv (unadjusted per README; adjustment
  lineage not independently verified), complete 390-minute ET sessions
  only, using the frozen loader. Reject malformed timestamps and exclude
  incomplete, duplicate or invalid OHLC sessions.
- Opening range: high/low of 09:30–09:44 ET (first 15 one-minute bars);
  range_open is the 09:30 bar open.
- Entry: open of next 1-minute bar after the first qualifying completed
  5-minute close strictly outside the range. One trade per session max.
  Signal decisions 09:50 through 15:50 inclusive (Study 9's registered
  amendment). Equality at either range edge is not a signal.
- Stop: opposite range edge; R = |entry − stop|. Skip the first qualifying
  signal if signed risk is nonpositive (gap through stop or zero risk);
  do not retry. No re-entry, trailing stop, pyramiding or overnight hold.
- Exit: resolve from entry on 1-minute bars; stop wins ties; gap through
  stop fills at worse of stop or bar open; gap through target fills at
  target. Unresolved positions close at 15:55 ET bar open, using open only.
- Cost levels: 0 / 5 / 10 / 20 bps per side, plus $1/side at positive
  levels, applied to actual modeled entry and exit notional. Short
  borrow availability assumed; borrow, financing and margin liquidation
  costs not modeled. Costs/gaps can exceed planned risk.

## Sizing and notional ceiling

Nominal capital $5,000; risk budget $50 (1%). Enforced modeled 2x
Reg-T intraday notional ceiling $10,000:
shares = max(1, min(floor(50 / R), floor(10000 / entry_price))).
Use stable decimal arithmetic for floors and width boundary. Flag a
binding cap (uncapped risk-sized shares exceed the notional floor) and
R > $50 (1-share floor). If even one share would exceed the ceiling,
no fill; this is not expected on SPY. Uncapped reference alone uses
max(1, floor(50 / R)). Fixed-capital replay is not a broker margin or
solvency simulation; no intra-trade mark-to-market drawdown claim.

## Preregistered arms

- arm0_baseline_2r: frozen Pattern Exit 2R, capped and uncapped for
  direct Study 9 comparison. Capped version is the verdict comparator.
- arm1_min_width_30bps: skip sessions where (range_high − range_low) /
  range_open < 0.0030 (0.30% minimum box width, inclusive), 2R target.
- arm2_morning_cutoff_1100: breakout decisions 09:50–11:00 ET inclusive;
  still hold to target, stop or 15:55 ET; 2R target.
- arm3_sma20_trend_align: long only if session_open > prior_20d_sma,
  short only if session_open < prior_20d_sma; 2R target. SMA is the mean
  of the previous 20 complete session closes, shifted one session; no
  trade until 20 prior complete sessions exist or on equality. Ignore
  disallowed-direction closes, then trade the first qualifying close.
- arm4_combined_1_5r (sole headline candidate): width >= 0.30%, morning
  cutoff inclusive, causal 20-SMA alignment, fixed 1.5R target.

No alternatives, no selection among arms.

## Attribution diagnostic (not a verdict arm)

Notional-matched random timing, share_matched mode: retain each headline
trade's date, direction, exact shares, opposite edge, 1.5R target policy
and exit/cost rules. Uniform choice from valid five-minute-grid opens
09:50–11:00 (inclusive actual entry), positive signed risk and same
shares within $10,000 entry notional. Candidate shares never rescaled
from random R; exclude candidates breaching the cap. Independent draws
with replacement, 2,000 paths, NumPy seed 945. Report mean path dollars
and mean trade R at all costs, 95% path total intervals and paired
session dollar differences. The realized headline trade selection and
direction are conditioned on hindsight; this is not a tradeable strategy
or a test of directional forecast skill; same shares are not identical
dollar notional or risk at different prices.

## Evaluation splits and verdict gate

2024-03-11 through 2026-03-13 is historical calibration / spent data,
split into 2024, 2025, spent 2026-01-01 to 2026-03-13 (49 sessions),
and full calibration. No historical result is eligible for a verdict.
Carry SMA through cohort boundaries. Record warm-up and skipped days.

Fresh chronological holdout only: 2026-03-16 onward, >= 40 traded
headline sessions. Use a separately supplied, previously unseen
contiguous chronological raw input (no overwrite of frozen CSV), and
carry historical SMA into it. Evaluate once through the first 40
headline traded sessions (all eligible sessions from March 16 through
that date, including idle sessions) to avoid optional stopping on P&L.
Do not claim freshness merely from dates: data must be unseen in
strategy development and independently provenance-verified before
verdict evaluation. With fewer than 40 trades, output status
"pending_fresh_holdout" / "underpowered in this window". With sufficient
fresh data Arm 4 is "supported" only if net P&L > 0 at 5 bps + $1/side,
the lower bound of the 95% session bootstrap interval is > 0, and total
net P&L strictly exceeds BOTH capped arm0 and spy_orb.py on the same
sessions at that cost; otherwise "not supported". No automatic
deployment even if supported. Frozen ORB comparison keeps its original
cash cap, cost-aware sizing and 1R/midpoint stop; rerun only in memory
or read archived results, never rewrite them.

## Reporting / registry lock

Before replay, commit this spec and its exact SHA-256 in both registry
files, together with the Study 9 holdout quarantine. Verify hashes at
runner startup. Output results/research/filtered_945_orb_study.json and
matching Markdown. Include dated trade ledgers and all cohorts for all
arms plus uncapped arm0, frozen ORB, and timing diagnostic. Sessions,
signals, trades, net dollars and R by cost, 5-bps direction breakdown
(long/short), win rate, avg win/loss R, PF, exit mix, binding cap and
wide-R flags, realized maximum dollar drawdown, worst single trade,
longest losing streak. Zero-trade sessions count as zero in session
means and bootstrap, not as wins or losses. R denominator is actual
shares times stop distance; undefined statistics are null. Percentile
bootstrap 2,000 IID session draws, NumPy seed 19, 95% interval for
mean dollars/session and mean trade R. Provide one-sided zero-centered
bootstrap add-one p and Bonferroni m = 25 prior registry entries + 7
current views (five arms, uncapped baseline, timing control) = 32;
historical p-values descriptive only; prior within-study searches
make this a lower bound on multiplicity. Direction splits descriptive,
never independently selected. Report provenance, no new data claims,
and byte-identical reproducibility.

No changes to any existing research result, frozen study or paper/live
trading behavior. Any later forward protocol requires separate approval.
