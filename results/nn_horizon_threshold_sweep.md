# SPY neural horizon and movement-label sweep

Four fixed combinations were retrained with the same features, model architecture,
training years, calibration years, probability margin (0.10), and first-breakout
definition. Here **5 and 10 mean basis points of SPY price movement**, not $5/$10
in SPY price. The frozen paper model remains the original 60-minute/10-bps artifact.

| Forecast horizon | Neutral band | Neural selections / 48 | Calls / puts | Neural correct | ORB correct on those same selections | Different direction |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 30 min | ±5 bps | 7 | 6 / 1 | 4 / 7 (57.1%) | 5 / 7 (71.4%) | 1 |
| 30 min | ±10 bps | 15 | 14 / 1 | 7 / 15 (46.7%) | 7 / 15 (46.7%) | 0 |
| 60 min | ±5 bps | 15 | 15 / 0 | 7 / 15 (46.7%) | 7 / 15 (46.7%) | 0 |
| 60 min | ±10 bps | 16 | 16 / 0 | 7 / 16 (43.8%) | 7 / 16 (43.8%) | 0 |

The one changed direction was **January 21, 2026**: the 30-minute/5-bps network
chose put against the ORB call; SPY rose 23.5 bps over the next 30 minutes, so
the changed call was wrong. Every other neural selection matched the ORB direction.
The smaller threshold did not establish an improved directional selector.

## Method and limits

- Training: 2024 complete SPY minute sessions; 2025 probability temperature and
  return-range validation; January 1–March 13, 2026 holdout. All four use the
  same 48 first-breakout sessions (one of 49 complete sessions never breaks).
- Each outcome is the SPY close **30 or 60 minutes after** the first breakout.
  A rise beyond +5/+10 bps is a call hit, a fall below −5/−10 bps is a put hit,
  and anything between is neutral. Changing horizon or band changes the label;
  compare each network to the ORB **on that network's selected sessions**.
- The neural rule abstains unless a directional class is highest and the up/down
  probability gap is at least 0.10. Abstentions are included in coverage; they
  are not counted as correct trades. Results on 7–16 selections are noisy.
- The 2026 holdout has now been inspected for four variants. Choosing a winner
  from this grid and calling it out-of-sample would be selection bias. New,
  untouched forward opportunities are required before promotion.
- These are **underlying-price classifications**. They do not model option
  contract selection, bid/ask, fill probability, fees, stop overshoot, dynamic
  trailing exits, or after-cost P&L. A 30-minute forecasting label does not
  itself change the paper option exit timing.

The exact per-day probabilities and price outcomes are in
`results/research/spy_mlp_*_validation.json`. The machine-readable comparison
is `results/nn_horizon_threshold_sweep.json`. Reproduce with
`python -m pip install -r requirements-train.txt` and `python nn_sweep.py`.
The script verifies that the production paper artifact's SHA remains unchanged.
