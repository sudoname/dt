# SPY intraday band comparison

Compare two entry bands on one SPY share replay. The hypothesis for each is that mean net dollars per eligible session exceeds zero. The prespecified paired comparison is time-of-day minus fixed ATR. The registry contains 22 earlier studies and diagnostics. The lab's 2026 holdout has been inspected in earlier studies. Freeze these rules before computing this comparison.

| Component | Rule |
| --- | --- |
| Input | Frozen `data/spy_1min.csv`, March 11, 2024 through March 13, 2026. Timestamps are UTC minute starts. Require all 390 valid regular-hours bars including volume for a trading session. |
| Fixed ATR | Open ± 0.4 × daily Wilder ATR(14), through the prior session. Seed with the mean of the first 14 full-session true ranges. The first available true range is high minus low. |
| Time-of-day | At each check, average the absolute return from open to that same completed minute over the previous 14 complete sessions. Upper = max(open, previous close) × (1 + average). Lower = min(open, previous close) × (1 − average). Multiplier 1. Use the observed prior close on the file's own price basis, including the close of an observed shortened session. The file's adjustment status is unverified. No separate ex-dividend correction. |
| Common history | Only completed full sessions update the ATR and the intraday-move history. Both arms start after the same warm-up. A missing previous close prevents both arms from trading and restarts their common warm-up. |
| Entries | Check at 10:00, 10:30, …, 15:30 ET. Compare the preceding minute close with the bands. Strictly above goes long, strictly below goes short. Fill at the next minute open. Ignore new signals while holding. |
| Exits | Check every completed minute after entry. Exit a long on a close below session VWAP, or a short above it, at the next minute open. VWAP uses cumulative typical price (high + low + close)/3 weighted by volume starting at 09:30. Zero cumulative volume disallows decisions. Exit any remaining position at the 15:55 ET open. A stop consumes its check, with re-entry allowed at a later half-hour. No target. |
| Sizing and costs | Fixed $5,000 gross entry notional with fractional shares, no compounding, identical share count at every cost level. Charge 0/5/10/20 bps per side on actual entry and exit notional plus $1 per side at positive levels. Five bps per side is the primary assumption. No borrow or financing charges. |
| Evaluation | Train 2024, validate 2025, holdout January 1 through March 13, 2026. No tuning. Include no-trade days. Report gross and net P&L, trades, mean per trade/session, break-even slippage per side after commissions and 95% date-resampled intervals. Pair by calendar day. |
| Inference | Use the lab's 2,000 session-bootstrap draws, seed 19. On holdout report centered-bootstrap p-values for two one-sided mean tests and a two-sided paired-difference test, with Bonferroni m=3 for this comparison only. Earlier ORB/exit investigations make the broader family larger. No promotion based on a retrospective result. |

This isolates the two entry-band definitions. Both arms use the same VWAP-only exit, fixed exposure and execution assumptions. The authors' complete strategy uses additional exit and sizing rules. The simulated share fills do not establish option returns.

[Original carousel](https://www.instagram.com/p/Df9PyhJjOVV/) · [Authors' implementation](https://concretumgroup.com/backtesting-riding-intraday-trends-in-us-markets-using-matlab/) · [NYSE early-close calendar](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx)
