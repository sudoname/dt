# Multi-symbol ORB replay

The SPY parity gate matched the entire published JSON. The universe run applies seasoning and liquidity criteria before each session.

| Cohort | Tradable symbol-days | Trades | Effective trades | Net USD at 5 bps | Date-clustered 95% CI, USD/symbol-day | Positive symbols |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| train | 142 | 84 | 84.0 | -501.98 | [-4.746, -2.329] | 0/1 |
| validation | 247 | 148 | 148 | -908.71 | [-4.767, -2.557] | 0/1 |
| holdout | 49 | 28 | 28 | -72.57 | [-4.014, 0.968] | 0/1 |

The after-cost clustered lower bound does not clear zero. There is no demonstrated positive edge.

The 5-bps scenario assumes 5 bps and $1 per side. No-trade symbol-days contribute zero. The effective trade count estimates the variance discount from same-date clustering at this cost. With one symbol, the two intervals coincide and cross-symbol breadth cannot be tested.

## DATA_SOURCE

The selected source for full-market minute history is Alpaca SIP. The input manifest for this replay covers SPY only. Its recorded adjustment policy is unverified. A multi-name run requires a common documented adjustment policy and a manifest covering every input. The frozen universe has no top-100 cap, so every qualifying name enters the study.

Run `python multi_symbol_orb.py`. To inventory additional existing CSVs, run `python universe_data.py --provenance PATH` with symbol-keyed source and adjustment metadata.

## Requested basket

SPY is the benchmark. Each requested symbol uses the study’s point-in-time eligibility rules and assumed 5 bps plus $1 per side.

| Symbol | Coverage | Holdout sessions | Trades | Net USD |
| --- | --- | ---: | ---: | ---: |
| AAPL | missing minute data | — | — | — |
| NVDA | missing minute data | — | — | — |
| AMD | missing minute data | — | — | — |
| QQQ | missing minute data | — | — | — |
| SNAP | missing minute data | — | — | — |
| BP | missing minute data | — | — | — |
