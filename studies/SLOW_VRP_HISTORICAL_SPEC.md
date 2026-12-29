# Slow VRP historical replay | frozen before scoring

Registered 2026-12-28, before any mark file was opened for outcome
evaluation. Adapts SLOW_VRP_DRAFT.md to a one-shot historical replay on
licensed Databento OPRA history. Descriptive diagnostic only: indicative
or historical evidence cannot qualify for promotion. No orders, no
broker connection, no deployment.

## Evidence (acquired before this registration, outcomes uninspected)

Databento `OPRA.PILLAR`, schema `cbbo-1m` (consolidated BBO, last sample
per minute). Raw DBN files and the Phase A selection manifest are kept
outside Git, pinned by SHA-256:

- Selection manifest `phaseA_selection.json`:
  `eab2613d0ec882f9def60336df2b2244dc9f91b1d1dd011019706eb1b864cf24`
  (itself lists the SHA-256 of every `chain_*.dbn.zst` and
  `marks_*.dbn.zst` evidence file)
- SPY raw daily closes `spy_daily.csv` (Tiingo, unadjusted):
  `8e35f8bf6a40ca3dc8413d2d41b3860b6d7e689ad06a1f699430e3ee1d3ef89a`

Only entry-window chain data and the Phase A leg selections were
inspected before freezing these rules. No mark beyond each cycle entry
window has been read.

## Candidate cycles and frozen leg selection (already executed, Phase A)

First session of each calendar month, 2024-01 through 2026-12, with a
standard third-Friday expiry 38-45 calendar days out. At the last
`cbbo-1m` sample at or before 15:45:59 ET in the 15:44-15:47 ET window:
Black-Scholes implied volatility from the quote mid with r=4.5%, q=1.1%,
T = calendar days to expiry / 365; select the SPY put nearest -0.27
delta within [-0.32, -0.22], ties to the lower strike; companion is the
same-expiry put exactly $5 below. Both legs require bid > 0, bid <= ask
and positive size on both sides. Any failure records a gap and skips
the cycle; 32 of 36 candidates selected, 4 gaps recorded. Entry sells
the short leg at bid and buys the long leg at ask: credit = short bid -
long ask, in dollars per share. Cycles with credit <= 0 are skipped.

## Replay rules (frozen, not yet executed)

- One contract per cycle in a single observation ledger. Skip any
  candidate whose entry session falls on or before the exit session of
  the previous open cycle (one spread at a time, per the draft).
- Daily mark: on each session after entry, the last `cbbo-1m` record at
  or before 15:45:59 ET (and at or after 15:30 ET) for each leg. A
  session where either leg lacks such a record, or has bid <= 0,
  crossed quotes, or zero size on a needed side, is a missing-mark day:
  record it, evaluate nothing, never reconstruct.
- Exit debit d = short ask - long bid (buy back short at ask, sell long
  at bid; no midpoint substitution). First qualifying exit, evaluated in
  this order on each mark day: profit d <= credit/2; loss d >= 2*credit;
  time: 21 or fewer calendar days to expiry. Exit at that day's d.
- Still open at expiry: settle at official intrinsic from the SPY raw
  close S on expiry date: debit = max(Kshort - S, 0) - max(Klong - S, 0).
- Fees: $1 per leg-side. Quote exits pay $4 round trip; expiry
  settlement pays only the $2 entry fees.
- Net per cycle in dollars: (credit - debit) * 100 - fees.
- A cycle whose expiry is after the last available mark session is
  unresolved: reported, excluded from completed-cycle statistics.
- Reserve per cycle: (5 - credit) * 100 + 4. Breach if a cycle's loss
  exceeds its reserve. Crash exposure is labelled untested unless some
  hold contains a SPY close at least 10% below the hold's entry-date
  close.
- Diagnostics: entry IV, hold length, missing-mark counts, SPY path.

## Verdict (fixed in advance)

- Fewer than 24 completed cycles: UNDERPOWERED.
- Otherwise INDICATIVE_POSITIVE requires all of: total net > 0; profit
  factor (gross wins / |gross losses|) > 1.2; no reserve breach; max
  drawdown of cumulative realized net <= 3 * mean cycle reserve.
  Any failure: NOT_SUPPORTED.
- Either way promotion stays BLOCKED. A positive result motivates only
  the separately registered forward OPRA capture with its own frozen
  power and inference plan, per the draft.

## Disclosure

Secondary inference, reported but not part of the verdict: IID bootstrap
of completed per-cycle nets, 20,000 draws, seed 1545, centered one-sided
add-one p for mean > 0, 95% interval, Bonferroni m = 32 (31 prior
registry rows plus this study).
