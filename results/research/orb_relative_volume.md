# Opening-range breakout with a relative-volume filter

One registered rule keeps breakouts whose cumulative share volume exceeds the same-time median over the preceding 20 complete sessions. All P&L uses the shared set of tradable symbol-days, including zero for a skipped entry.

| Period | Symbol-days | Trades kept / baseline | Baseline net | Filtered net | Difference per symbol-day (paired 95% CI) |
| --- | ---: | ---: | ---: | ---: | --- |
| train | 837 | 172/387 | $-1,549.81 | $-433.91 | $1.33 [0.381, 2.328] |
| validation | 1352 | 312/657 | $-3,090.61 | $-1,947.25 | $0.85 [0.088, 1.674] |
| holdout | 245 | 64/122 | $-411.13 | $-271.32 | $0.57 [-1.063, 2.516] |

The table assumes 5 bps per side plus $1 per side. Intervals resample trading dates jointly. The JSON includes the 0, 10 and 20 bps scenarios and the filtered arm’s own interval.

| Period | Mean gross return to frozen exit, kept / skipped (bps per trade) | Quote-marked trades / baseline | Quote-net baseline / filtered (USD) |
| --- | ---: | ---: | --- |
| train | 10.72 / 4.47 | 0/387 | unavailable / unavailable |
| validation | 2.61 / 7.48 | 0/657 | unavailable / unavailable |
| holdout | 7.10 / 8.50 | 0/122 | unavailable / unavailable |

| Period | Mean displayed round-trip spread cost vs midpoint, kept / skipped (USD) | Marked round trips, kept / skipped |
| --- | ---: | ---: |
| train | unavailable / unavailable | 0 / 0 |
| validation | unavailable / unavailable | 0 / 0 |
| holdout | unavailable / unavailable | 0 / 0 |

Quote marks use displayed ask and bid, frozen sizes and exit minutes, a bid-trigger proxy for intraminute exits, and an assumed $1 per side. An unknown entry or exit suppresses the affected arm’s net. Insufficient displayed ask size at entry scores zero. The per-trip spread figures cover only resolved quote marks. The JSON reports entry and exit half-spreads and coverage for each group.

The 2026 baseline period had already been inspected. This retrospective comparison cannot promote a strategy.
