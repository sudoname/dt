# Options profitability evidence validation

Status: proposed, no results or promotion. Preserve the November 24 cohort, frozen artifacts and original SPY data. Paper only.

## Work order
1. Run capture_readiness.py, paired_report.py, execution_quality.py and strategy_report.py on credentialed server; reconcile exact orders, fees, quantities and capture gaps. Never export secrets or raw private data.
2. Run profitability_tournament.py with pinned training requirements; publish aggregate results and regenerate dashboard. Extend SIP bars in a separate hashed archive through latest complete session. Acquire historical OPRA quotes for Williams %R 13 opportunities and short-premium pairs; record missingness and entitlement failures. Keep original archive immutable.
3. Reuse option_shadow.py and option_capture.py. Compare marketable ask/bid execution and bounded limits using only quotes available at decision/arrival; enforce size, freshness, latency, fees, stop overshoot and missed fills. Multi-leg execution requires synchronized quotes; no synthetic fallback. Separate mark-derived and exact-fill evidence.
4. Register a separate model experiment before examining evaluation outcomes: predict net option P&L, probability of profit and fill probability using point-in-time underlying and option features. Compare classical, LightGBM and MLP with ORB and no-trade. Train/validation chronological, purge overlapping labels, reserve fresh untouched evaluation and future paper cohort. Count confirmed missed fills and abstentions as zero; unresolved outcomes block promotion. Report per-opportunity net expectancy, drawdown, coverage, date-block confidence intervals, multiple-testing correction and friction stress.
5. Preserve existing forward protocol and its April 1 2027 review. New arms require separately frozen protocol and explicit paper activation. No live orders. PR #4 remains independent research.

## Acceptance
Reproducible reports, tests for temporal integrity and execution accounting, dashboard coverage and evidence labels, no private data leakage. Existing suites pass and frozen artifacts unchanged. Historical marks cannot promote a strategy. Server data and entitlements are external blockers; report them rather than invent results.
