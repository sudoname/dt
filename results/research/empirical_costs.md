# Cost of the frozen SPY studies

| 2026 holdout | Assumed 0 bps | Assumed 5 bps | Assumed 10 bps | Assumed 20 bps | Empirical |
| --- | ---: | ---: | ---: | ---: | --- |
| Frozen ORB, net dollars, bps per side | +118.04 | −72.57 | −207.18 | −476.40 | Insufficient share fills |
| Exit/vol 60-minute baseline, mean underlying bps per breakout, round-trip cost | +6.36 | +1.36 | −3.64 | −13.64 | Insufficient share fills |

ORB charges an assumed $1 per side for positive cost levels. Of 150 exit policies, zero cleared 10 bps round trip in both train and validation. The pre-existing 60-minute baseline is reported separately from that selection.

The November 23–25 option autopsy has 9,785 indicative observations. The 25th, 50th and 75th percentiles of full spread were 0.605%, 0.922% and 1.955% of **option premium**. The two paper round trips share a contract and a trading date. Their nearest-quote slippage estimates have too little independent coverage to calibrate execution. The autopsy excludes five equity fills and carries no corresponding share execution prices. All three capture dates follow the historical replay.

Run `python empirical_costs.py` for cohort-level results. Optional read-only inputs are `--options-db`, `--forward-db` and `--stock-feed`. Share replay uses earlier, same-instrument fill-to-mid observations and keeps the original fees as assumptions. The minimum sample for estimation is a research convention of 20 fills per side on five dates per side.
