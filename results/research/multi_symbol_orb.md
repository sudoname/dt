# Multi-symbol ORB replay

The SPY parity gate matched the entire published JSON. The universe run applies seasoning and liquidity criteria before each session.

| Cohort | Tradable symbol-days | Trades | Effective trades | Net USD at 5 bps | Date-clustered 95% CI, USD/symbol-day | Positive symbols |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| train | 837 | 387 | 265.55 | -1549.81 | [-3.423, -0.312] | 1/7 |
| validation | 1352 | 657 | 377.82 | -3090.61 | [-3.592, -0.914] | 1/7 |
| holdout | 245 | 122 | 74.01 | -411.13 | [-4.533, 1.218] | 0/5 |

The after-cost clustered lower bound does not clear zero. There is no demonstrated positive edge.

| Holdout assumed bps per side | P&L, USD | Mean USD per tradable symbol-day | Date-clustered 95% CI |
| ---: | ---: | ---: | --- |
| 0 | 369.67 | 1.509 | [-1.461, 4.556] |
| 5 | -411.13 | -1.678 | [-4.533, 1.218] |
| 10 | -947.92 | -3.869 | [-6.975, -0.808] |
| 20 | -2021.51 | -8.251 | [-11.621, -5.108] |

The zero-cost case has no fees. The 5, 10 and 20 bps cases each include an assumed $1 per side.

No-trade symbol-days contribute zero. The effective trade count estimates the variance discount from same-date clustering at this cost. The positive-symbol count includes each symbol with tradable sessions in the cohort.

## DATA_SOURCE

The selected source for full-market minute history is Alpaca SIP. The input manifest for this replay covers 7 symbols. Its recorded adjustment policy is raw (as-traded price and volume). A multi-name run requires a common documented adjustment policy and a manifest covering every input. The frozen universe has no top-100 cap, so every qualifying name enters the study.

To reproduce the replay, pass the directory containing the archived manifest and CSVs to `python3 multi_symbol_orb.py --directory INPUT_DIRECTORY --out OUTPUT.json`. To inventory additional existing CSVs, run `python universe_data.py --provenance PATH` with symbol-keyed source and adjustment metadata.

## Requested basket

SPY is the benchmark. Each requested symbol uses the study’s point-in-time eligibility rules and assumed 5 bps plus $1 per side.

| Symbol | Coverage | Holdout sessions | Trades | Net USD |
| --- | --- | ---: | ---: | ---: |
| SPY | evaluated | 49 | 28 | -72.57 |
| AAPL | evaluated | 49 | 20 | -86.37 |
| NVDA | evaluated | 49 | 23 | -84.46 |
| AMD | evaluated | 49 | 21 | -102.86 |
| QQQ | evaluated | 49 | 30 | -64.86 |
| SNAP | no eligible holdout sessions | 0 | 0 | — |
| BP | no eligible holdout sessions | 0 | 0 | — |
