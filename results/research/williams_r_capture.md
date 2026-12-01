# How much of the rebound did the call capture?

**Holdout option result.** SPY: unresolved, AAPL: unresolved, NVDA: unresolved. Historical quotes price 0 of 13 completed underlying opportunities, with known missed entries tabulated below.

The registered test compares one 0.90-delta call with 100 entry-date shares. Upside capture uses positive stock moves. Net expectancy includes every completed opportunity, losses and confirmed missed entries. The matched stock and call use the same 09:32 ET windows.

| Symbol | Cohort | Stock trades | Share win % / PF | Net shares, $5k | 95% CI, $/session | Buy & hold % | Winning stock moves | 80% hurdle, $ | Call fills / misses / unknown | Call capture % | Call net $ / mean $ |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: |
| SPY | train | 14 | 78.6 / 6.21 | 492.30 | [0.518, 4.883] | 14.64 | 11 | 5,750.30 | 0 / 0 / 14 | — | — / — |
| SPY | validation | 10 | 70.0 / 2.64 | 234.84 | [-0.333, 2.410] | 15.53 | 7 | 4,166.80 | 0 / 0 / 10 | — | — / — |
| SPY | holdout | 3 | 100.0 / ∞ | 94.45 | [0.000, 5.087] | -3.55 | 3 | 1,259.53 | 0 / 0 / 3 | — | — / — |
| AAPL | train | 11 | 63.6 / 4.38 | 648.77 | [-0.784, 8.528] | 44.55 | 8 | 2,776.84 | 0 / 0 / 11 | — | — / — |
| AAPL | validation | 14 | 71.4 / 2.67 | 692.54 | [-0.931, 6.961] | 9.05 | 10 | 4,287.11 | 0 / 0 / 14 | — | — / — |
| AAPL | holdout | 5 | 60.0 / 0.92 | -24.81 | [-14.540, 11.571] | -8.26 | 3 | 1,331.84 | 0 / 0 / 5 | — | — / — |
| NVDA | train | 11 | 45.5 / 0.86 | -186.46 | [-9.261, 7.225] | 55.17 | 5 | 2,291.96 | 0 / 0 / 11 | — | — / — |
| NVDA | validation | 15 | 40.0 / 0.83 | -225.95 | [-5.838, 4.648] | 36.94 | 6 | 2,443.99 | 0 / 0 / 15 | — | — / — |
| NVDA | holdout | 5 | 40.0 / 1.82 | 80.54 | [-3.744, 7.816] | -5.18 | 3 | 583.02 | 0 / 0 / 5 | — | — / — |

An em dash denotes an unmeasured or undefined value. A confirmed miss earns zero. Missing quotes leave option P&L unresolved. The 80% hurdle is a dollar target on 100 shares per winning opportunity, distinct from the after-cost P&L on the $5,000 sleeve.

## What the execution delay changed

The reference buys at the next open and sells at the close that produces the exit signal. The matched replay buys at 09:32 and sells at 09:32 on the first complete session after the exit signal. For both share replays the fixed sleeve pays 5 bps plus $1 each side. A cohort follows its actual exit date.

| Symbol | Holdout reference trades | Reference net $ | Reference 80% hurdle $ | Matched trades | Matched net $ | Unfinished stock opportunities at cutoff |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SPY | 3 | 69.01 | 982.40 | 3 | 94.45 | 1 |
| AAPL | 5 | -125.12 | 808.80 | 5 | -24.81 | 0 |
| NVDA | 5 | -123.82 | 203.20 | 5 | 80.54 | 0 |

## Evidence

SPY uses the parent’s frozen bars, whose corporate-action adjustment is unknown. AAPL and NVDA use verified raw Alpaca SIP bars. NVDA’s ten-for-one split is applied to signal history and share/contract quantities across June 10, 2024. No separate cash dividends are credited.

0 historical option quote files were supplied to this run. The JSON records hashes, entry and exit dates, the share moves, and the exact result or evidence gap for each call.

The coordinated stock and option times avoid a fill on the close that first revealed the exit. Stock minute opens and displayed option quotes are execution proxies. Actual fills can differ. SPY’s holdout has already been inspected. The three named symbols do not establish a generalizable edge.

[Registered rules](../../studies/williams_r_capture_protocol.md) · [Trade ledger](williams_r_capture.json) · [Required Eastern-time snapshots](williams_r_capture_quotes.csv)

## Reproduce

Point the script at the archived SIP basket. Supply Cboe Option Quote Intervals CSVs or single-level ZIPs. Include Calcs on the 09:31 full standard-call chains. The `--full-chain` flag declares that every supplied selection snapshot covers all potentially eligible calls. Use `--quotes` for partial series to support fills. A partial entry chain alone cannot identify the winning contract. Running with stock data alone produces the coverage audit.

```sh
python williams_r_capture.py --basket archives/sip_basket
python williams_r_capture.py --basket archives/sip_basket --full-chain /data/chains/*.zip --quotes /data/fills/*.csv
```
