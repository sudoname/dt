# Complementary strategy research — preregistration v1

Date: 2026-12-27. Research only; no broker calls, orders, promotion, or
changes to existing studies, forward_protocol.json, raw data or paper arms.
Parent: structural-risk-premia PR #8 at 84db32a; PR #7 momentum and PR #10
filtered ORB remain governed by their frozen specs. Do not rerun their spent
holdouts as confirmation.

## New primary hypotheses

A. Williams %R: fixed N=2; long only, buy next open after %R < -90 on
a completed close, sell next open after close > previous high or %R > -30.
One position per asset, no stops, no pyramiding, no same-close fills.
Undefined range => no %R signal; prior-high exit still valid. No new signal
on exit-signal close. The next-open exit deliberately removes the optimistic
same-close convention from the original study. No parameter sweep.

B. Diversified ETF trend proxy: on the final session of each calendar month,
compute each asset's 252-session total return (close[t]/close[t-252]-1).
Hold asset for next month if strictly positive, otherwise cash; transact
at next session open. No leverage, shorts, ranking or volatility timing.
This is a long/cash multi-asset ETF proxy, NOT a long/short futures study.
Full futures follow-up needs contract rolls, margin, collateral and borrow
evidence and separate registration.

Frozen nine-symbol basket: SPY, QQQ, IWM, EFA, EEM, TLT, IEF, GLD, DBC.
Equal initial capital per asset, independently compounded sleeves; no
cross-sleeve rebalancing. This is a present-day named basket, not a
survivorship-free market universe. Do not drop symbols due to results.
Each hypothesis compares net daily portfolio return against equal-initial-
weight buy-and-hold of the same basket at identical costs, plus cash
and exposure as descriptive references. Test incremental value rather
than choosing the best instrument after scoring.

## Data and chronology

Daily adjusted OHLC, consistent dividend/split total-return basis; calendar
from independently verified exchange sessions.csv. Require all nine assets
on every listed session, strictly ordered dates, no duplicates, valid OHLC,
source/adjustment/calendar/availability/reviewer declarations and exact
SHA-256 digests of both CSV files. Require 253 complete warmup sessions
before 2008, historical coverage beginning no later than 2007-01-03.
Train 2008–2021; validation 2022–2026; prospective holdout 2027–2036.
Historical results including original 2024–Mar 2026 are descriptive only.
Freeze before opening future observations; no historical promotion.
Each split starts cash and positions flat. Warmup for indicators only;
first signal evaluated at first split close; force end-of-split liquidation
at last open; exclude last close signal. Do not count forced liquidation
as a completed natural trade for sample floors. Partial current-year
holdouts are monitored as descriptive only; final gate at end of 2036
without optional stopping. No synthetic replacement or imputed missing bars.
Calendar verification and data access attestations are independent human
requirements; hash checks alone do not establish provenance.

Costs: $100,000 initial portfolio, fractional fully funded sleeves, 5 and
10 bps per side plus $1 per executed buy/sell; no costs while cash, zero
interest. 0 bps / $0 diagnostic only. Open-price slippage included in
bps scenario, gaps realized through actual next opening prices. Daily
equity marked at close, including open positions; report annualized return,
daily net expectancy, excess vs benchmark, max drawdown, annualized
Sharpe, expected shortfall, trade PF, exposure, completed trades and
turnover, per-symbol counts and P&L, daily aligned equity and trade ledger.

Joint circular 20-session block bootstrap, seed 20261227, 20,000 draws.
Report raw one-sided centered p-value and adjusted p=min(1,m*p), and
one-sided lower bound at .05/m. m=256 conservative floor covering the
29 rows on parent plus two separately registered ORB studies, 25 prior
Williams variants, 150 exit policies and the two new hypotheses; if audited
family size exceeds 256, increase m before holdout release. Shared date
resampling across strategies and benchmarks. Gate: complete prospective
window, >=100 naturally completed trades and >=756 sessions, positive
net expectancy and excess after base and double costs, adjusted lower
bound above zero, adjusted p<.05, trade PF >=1.25, drawdown <=20%, and
independent forward paper review. Underpowered or missing evidence blocks
confirmation. No automatic promotion.

## Existing tracks and portfolio

VRP: retain PR #8 slow VRP draft, no order route; activate research only
after final registration and licensed contemporaneous OPRA with both legs,
size, fixed expiry/delta/exit rules, max-loss reserve, gap/assignment and
settlement handling. Indicative quotes or modeled premiums cannot qualify.
Momentum: finish exactly eight PR #7 arms and matched random controls using
the point-in-time adjusted, delisting-inclusive export; do not rewrite spec.
Filtered ORB: preserve PR #10 Arm 4 and its 40 fresh traded-session gate;
quote-cost study only, no further price-rule searches. Capture executable
quotes with sizes and actual fee/fill evidence, never replace missing quotes
with zero cost. Short-premium ORB and Triple RSI remain observation-only.

Portfolio diagnostic (not a promotion gate or allocation recommendation):
only after all four independent sleeves (VRP, Williams, momentum, trend)
have compliant daily marked returns, align common dates, report missing
coverage, compare equally weighted daily rebalanced hypothetical composite
against standalone VRP and equal-weight equity benchmark. Rebalancing cost
must be modeled separately before implementation; no portfolio claim
on unpriced rebalance or incomplete sleeve data. Show rolling correlation,
drawdown overlap, worst 5% VRP days, equity selloff stress, expected
shortfall, exposure and marginal risk contributions. No optimization
or missing-as-zero substitution. Separate portfolio registration before
any confirmatory portfolio scoring.
