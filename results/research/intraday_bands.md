# SPY breakout bands with a VWAP exit

Both entry rules lost money trading SPY shares in the 49-session holdout ending March 13, 2026. With a fixed $5,000 position, the fixed ATR rule lost $33.77 before costs and the time-of-day rule lost $104.94. At 5 bps per side plus $1 per order, those losses increased to $572.81 and $524.97.

## Primary results

| Period | Eligible sessions | Entry band | Trades | Gross P&L | Net P&L | Net per trade | Net per eligible session | 95% interval per session |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2024 training | 188 | Fixed ATR | 190 | $139.79 | −$1,190.04 | −$6.26 | −$6.33 | [−$9.31, −$3.03] |
| 2024 training | 188 | Time-of-day | 188 | $284.52 | −$1,031.28 | −$5.49 | −$5.49 | [−$8.26, −$2.85] |
| 2025 validation | 247 | Fixed ATR | 268 | $517.46 | −$1,358.70 | −$5.07 | −$5.50 | [−$9.85, $0.15] |
| 2025 validation | 247 | Time-of-day | 232 | $347.60 | −$1,276.53 | −$5.50 | −$5.17 | [−$7.85, −$2.28] |
| 2026 holdout | 49 | Fixed ATR | 77 | −$33.77 | −$572.81 | −$7.44 | −$11.69 | [−$19.25, −$4.56] |
| 2026 holdout | 49 | Time-of-day | 60 | −$104.94 | −$524.97 | −$8.75 | −$10.71 | [−$16.27, −$5.62] |

## What changed after costs

The time-of-day band made 17 fewer holdout trades and saved $119.01 in assumed trading costs. Its gross P&L was $71.17 worse. The resulting net advantage was $47.84, or $0.98 per eligible session. The paired 95% interval was −$5.31 to +$7.22 per session. At the primary cost level, 13 of 77 fixed ATR trades and 10 of 60 time-of-day trades made money.

| Holdout cost per side | Fixed ATR | Time-of-day |
| --- | ---: | ---: |
| Zero cost and zero commission | −$33.77 | −$104.94 |
| 5 bps plus $1 | −$572.81 | −$524.97 |
| 10 bps plus $1 | −$957.86 | −$825.00 |
| 20 bps plus $1 | −$1,727.95 | −$1,425.05 |

Even with zero spread or slippage, charging just the two $1 commissions would leave holdout losses of $187.77 and $224.94. The one-sided holdout p-values for positive mean session P&L were 0.998 for fixed ATR and 1.000 for time-of-day. The paired two-sided p-value was 0.736. All three were 1.000 after Bonferroni adjustment within this study. The registry contained 22 prior studies and diagnostics, and earlier studies had already inspected this historical holdout.

## Scope and reproducibility

The lab's frozen SPY minute data cover March 11, 2024 through March 13, 2026. Of 498 complete sessions, 14 seeded the indicators and 484 were scored. Six shortened or incomplete sessions were excluded from the full-session sample. Both arms checked entries on the half hour and exited on the first adverse completed-minute VWAP signal or at 15:55 ET. Both filled using next-minute bar opens. Fractional sizing and short availability are assumed. The study uses the input's observed prior close with unverified dividend-adjustment history. The paper's published performance also reflects its own exit and sizing rules. Historical option bid/ask pairs for these trades were unavailable, so option expectancy is unresolved.

Run `python intraday_bands.py` to recreate the JSON and 1,015-trade CSV. The cash P&L in each cohort and cost scenario reconciles to the individual fills. Linux and Windows produced identical trade ledgers and statistics.

[Study protocol](../../studies/intraday_bands.md) · [Machine-readable results](intraday_bands.json) · [Trade ledger](intraday_bands_trades.csv)
