# Historical option quote missingness and entitlement record — 2026-12-07

Work order (studies/options_profitability_validation.md, item 2): "Acquire
historical OPRA quotes for Williams %R 13 opportunities and short-premium
pairs; record missingness and entitlement failures. Keep original archive
immutable." This document is that record. No synthetic price was created;
every gap below stays open as recorded missingness.

## Entitlement probes (run 2026-12-07 from the credentialed host)

Each endpoint was probed with the live paper-account market-data keys
(names only; values never leave the host). Historical windows used a
settled past session (2025-06-02) to avoid recency restrictions.

| capability | endpoint | parameters | HTTP status |
|---|---|---|---|
| Stock NBBO quote history (SIP) | `data.alpaca.markets/v2/stocks/quotes` | `feed=sip, asof=-` | **200** (quotes returned) |
| Option NBBO quote history | `data.alpaca.markets/v1beta1/options/quotes` | any symbol/window | **404** (endpoint not available on this entitlement) |
| Option chain snapshot, OPRA feed | `data.alpaca.markets/v1beta1/options/snapshots/{underlying}` | `feed=opra` | **403** (OPRA agreement not signed) |
| Option chain snapshot, indicative feed | same | `feed=indicative` | 200 (present-day indicative only) |

Consequence: historical option NBBO is unobtainable on this account by
any route. Stock NBBO history **is** available, which separately closed
the orb-relative-volume SIP quote gap (see
results/research/orb_relative_volume.md); nothing about that capability
helps the two option-quote gaps below.

## Williams %R capture — 0 of 13 completed holdout opportunities priced

The frozen capture protocol (sha256
`8625b376da3c601a8631c143e5d2442bd3ef6a67c960288744907c3c2239f9e0`,
results/research/williams_r_capture.json → `protocol_sha256`) requires,
per opportunity, a full standard-call OPRA NBBO chain snapshot at the
09:31 ET selection minute with contemporaneous Greeks (delta 0.85–0.95,
25–35 DTE), plus entry and exit NBBO with sizes. The exact requirement
manifest is committed at
results/research/williams_r_capture_quotes.csv:

- 266 required snapshots: 89 selection, 89 entry, 88 exit;
  by symbol AAPL 90, NVDA 93, SPY 83;
  dates 2024-03-22 through 2026-03-13.
- 14 opportunities fall in the 2026 holdout window (AAPL 5, NVDA 5,
  SPY 4), of which 13 completed on the underlying side — the "13
  opportunities" of the work order; the 14th was pending at the data
  cutoff.

Every one of the 266 snapshots requires either option quote history
(HTTP 404) or an OPRA chain snapshot (HTTP 403). Therefore
`option_files` in williams_r_capture.json remains `[]` and all call
fill/miss counts remain 0/0/N. The protocol explicitly forbids the
available substitutes: "Minute option trade bars, daily chains,
indicative quotes and present-day Greeks do not establish historical
execution... do not create synthetic historical prices." Closing this
gap requires either signing the OPRA agreement / upgrading the options
data entitlement, or purchasing Cboe Option Quote Intervals CSVs as
listed in the study's reproduce section. Both are external acquisitions
needing owner approval (no purchases without approval).

## Short-premium pairs — 0 captured two-leg quote pairs on 485 breakouts

results/research/short_premium_study.json (source_sha256
`1e279248bf80fbd78df0893b54906f0f218ef863aa01b094cc7b16f4d0668249`)
prices 485 of 485 breakout events with a Bachelier model proxy
(underlying-bps, never measured option P&L). The quote comparison —
one short ATM call plus one short put at the captured strike, entry at
the first synchronized fresh pair within 60s of the break, closeout at
the session close — has 0 identical two-leg model-vs-quote pairs in
every window (train/validation/holdout). Two independent causes, both
recorded here:

1. The repository's live captures from the standard option-capture
   service end at 15:45 ET, so no raw 0-DTE pair exists at both the
   breakout and the 16:00 close for the historical cohort.
2. Backfilling those pairs would need historical option NBBO, which is
   HTTP 404/403 per the matrix above.

The "Captured ATM bid-to-ask closeout" column therefore stays
"Insufficient data" and there is no measured variance premium or
after-spread edge for the historical cohort. Only prospective capture
(extending the live capture window through the close) or an entitlement
upgrade can populate it; neither retroactively creates the 2024–2026
history.

## Immutability statement

The original archives (archives/options_historical, the registered SIP
bar basket, and data/spy_1min.csv) were not modified. All acquisition
code used for the probes is GET-only. No fabricated quotes, Greeks, or
fills entered any result file.
