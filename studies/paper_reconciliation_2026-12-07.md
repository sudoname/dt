# Paper evidence reconciliation — 2026-12-07

Exact-order audit of the live forward cohort (protocol start 2026-11-24),
run with `forward_report.py` and `paired_report.py` at commit `01665d6`
against read-only copies of the server evidence databases
(`forward_evidence.sqlite`, `option_evidence.sqlite`). Order and execution
IDs are shortened to 8 hex characters; full values live only in the
private evidence database. No modeled mark enters any figure below.

## Decision → order → execution → fee chain

Broker FILL activity IDs carry the execution ID as their `::`-suffix;
OCC clearing fees reference that `execution_id` exactly (no `order_id`).
`reconcile()` joins fees to orders only through these broker-given
identities — nothing is inferred.

| candidate_id | contract | leg | order | execution | fill | OCC fee |
|---|---|---|---|---|---|---|
| SPY:2026-11-25:orb | SPY261127C00703000 | entry | c8b1b30c | d29696b9 | buy 1 @ 6.34 | 0.03 |
| SPY:2026-11-25:orb | SPY261127C00703000 | exit | 338f3ee8 | 73eb4d27 | sell 1 @ 6.06 | 0.03 |
| SPY:2026-11-25:orb:neural | SPY261127C00703000 | entry | 6b092e8c | 7c0f74d7 | buy 1 @ 6.58 | 0.03 |
| SPY:2026-11-25:orb:neural | SPY261127C00703000 | exit | 17bae531 | 72ac8f8a | sell 1 @ 5.22 | 0.03 |
| SPY:2026-11-27:orb | SPY261130P00722000 | entry | e679405e | 9ad6754f | buy 1 @ 5.53 | 0.03 |
| SPY:2026-11-27:orb | SPY261130P00722000 | exit | 33dae6d1 | 9f2c2efa | sell 1 @ 5.20 | 0.03 |

## Reconciled decisions (state = fill_backed_after_order_fees)

| candidate_id | P&L before fees | order-linked fees | P&L after fees |
|---|---:|---:|---:|
| SPY:2026-11-25:orb | -28.00 | 0.06 | -28.06 |
| SPY:2026-11-25:orb:neural | -136.00 | 0.06 | -136.06 |
| SPY:2026-11-27:orb | -33.00 | 0.06 | -33.06 |
| **sum_after_order_fees** | | | **-197.18** |

All remaining protocol sessions are abstained/unfilled (no order_link, no
fills), so no other decision can carry a fill-backed state.

## Session-aggregate fees — reported, never allocated ($0.28 total)

CAT/ORF/TAF/REG fees arrive as per-session aggregates with no order or
execution identity; they are counted in `unallocated_fee_usd`
(10 activities, $0.28) and never guessed onto orders.

| date | CAT | ORF | TAF | REG |
|---|---:|---:|---:|---:|
| 2026-11-23 | 0.01 | — | — | 0.09 |
| 2026-11-25 | 0.01 | 0.06 | 0.01 | 0.03 |
| 2026-11-27 | 0.01 | 0.03 | 0.01 | 0.02 |

## Pre-protocol activity (excluded)

2026-11-23 (one day before protocol start): five SPY **equity** fills —
buys 4 @ 721 / 1 @ 720.94 / 1 @ 721.17 (order 70c17069), sells
5 @ 722.22 / 1 @ 722.15 (order 4f372ad7). No order_link exists for them;
they are excluded by protocol date and never enter options accounting.
The 2026-11-23 CAT/REG fees above belong to this equity session.

## Paired report (post-fix) and promotion gate

- candidate sessions 9, paired-complete 9 (was 7 before the
  execution_id fee linkage; the three fill-backed decisions were stuck
  at `fill_backed_fee_unknown`), 1 pre-protocol session excluded.
- exact entry fills: **3** (was 0).
- totals after order fees: baseline **-61.12**, neural **-136.06**,
  paired neural-minus-baseline **-74.94**; session-bootstrap 95% lower
  bounds: neural -408.18, paired -324.00.
- promotion: **blocked**. Requirements: >= 60 complete sessions,
  >= 100 exact entry fills, complete independent quote capture, no
  unresolved results, positive absolute neural after-fee P&L and paired
  delta, positive bootstrap lower bounds. Current evidence fails the
  sample-size gates and every P&L total is negative, so blocking is the
  correct outcome, not a defect.
