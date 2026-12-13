# Does the option trade match its underlying proxy?

**SPY / triple.** 5 opportunities over 498 sessions; 0 matched pairs; 0 of 14 required chain snapshots present. Verdict: unresolved.

A pair is matched only when the proxy trade completed and the call was priced from captured NBBO end to end. Anything else is named, never imputed: a missing quote is not a free fill and an open position stays outside realized numbers.

| Entry | Exit | Proxy net $ | Option status | Option net $ | Delta $ |
| --- | --- | ---: | --- | ---: | ---: |
| 2025-01-03 | 2025-01-06 | 67.31 | unresolved_chain | - | - |
| 2025-02-26 | 2025-03-18 | -267.77 | unresolved_chain | - | - |
| 2025-11-19 | 2025-11-25 | 52.34 | unresolved_chain | - | - |
| 2025-12-18 | 2025-12-22 | 39.66 | unresolved_chain | - | - |
| 2026-03-13 | - | - | unresolved_chain | - | - |

## Missing chain evidence

| Symbol | Date | Time ET | Purpose |
| --- | --- | --- | --- |
| SPY | 2025-01-03 | 09:31:00 | selection |
| SPY | 2025-01-03 | 09:32:00 | entry |
| SPY | 2025-01-06 | 09:32:00 | exit |
| SPY | 2025-02-26 | 09:31:00 | selection |
| SPY | 2025-02-26 | 09:32:00 | entry |
| SPY | 2025-03-18 | 09:32:00 | exit |
| SPY | 2025-11-19 | 09:31:00 | selection |
| SPY | 2025-11-19 | 09:32:00 | entry |
| SPY | 2025-11-25 | 09:32:00 | exit |
| SPY | 2025-12-18 | 09:31:00 | selection |
| SPY | 2025-12-18 | 09:32:00 | entry |
| SPY | 2025-12-22 | 09:32:00 | exit |
| SPY | 2026-03-13 | 09:31:00 | selection |
| SPY | 2026-03-13 | 09:32:00 | entry |

## Reproduce

Running with stock data alone produces this coverage audit; Cboe chain files price the pairs. Promotion is always BLOCK here.

```sh
python mean_reversion_discrepancy.py --symbol SPY
python mean_reversion_discrepancy.py --symbol SPY --full-chain chains/*.zip --quotes fills/*.csv
```

[Registered protocol](../../studies/triple_rsi_discrepancy_protocol.md) - [Machine-readable report](triple_rsi_discrepancy.json)
