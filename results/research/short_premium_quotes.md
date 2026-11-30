# Short premium at the breakout

| Window | Model, 100-bps wings, mean underlying bps | Captured ATM bid-to-ask closeout | Identical two-leg model vs quote pairs |
| --- | ---: | --- | ---: |
| Train, 2024 | +7.41 | Insufficient data | 0 |
| Validation, 2025 | +9.93 | Insufficient data | 0 |
| Holdout through March 13, 2026 | +23.28 | Insufficient data | 0 |

The published autopsy contains later-expiring options. The repository contains no raw 0-DTE pairs at the breakout and close. Captures from the standard service end at 15:45 ET. There is no measured variance premium or after-spread edge for the historical cohort.

Run `python short_premium_study.py --mode comparison --options-db PATH` to price the captured ATM pair at its bids and close it at the same contracts’ asks. Choose the captured feed with `--option-feed`. Indicative quotes remain labeled. The paired comparison prices the **same two-leg structure** with the Bachelier model on matched sessions. The original four-leg modeled study is a separate column. Its protective wings have no corresponding quotes in the capture schema.
