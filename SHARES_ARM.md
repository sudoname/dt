# Shares forward arm — pre-registered specification (not yet active)

A paper-only forward test of the one expression that cleared its measured
costs in research: SPY **shares** (never options) on the first opening-range
breakout, held for a fixed horizon. This document freezes the rules before
any order is placed so later results cannot be shaped by hindsight. It is a
separate arm: the frozen options forward protocol in [FORWARD.md](FORWARD.md)
and [PAPER.md](PAPER.md) is not modified, and promotion of any strategy
remains blocked until the scheduled review.

## Why this arm exists

`results/research/exit_vol_study.json` (selection on train+validation only)
shows the first ORB breakout carries ~+3 bps gross underlying drift per trade
that no option expression can survive, but that at share-level costs (~1 bps
round trip) the policy "no stop, no target, hold 120 minutes" nets ~+2.0
bps/trade on both in-sample cohorts (win rate 52–55%). The purpose of this
arm is to verify that tiny edge survives real paper execution, not to make
money: at unlevered scale it approximates +5%/yr on deployed capital.

## Frozen rules

1. **Instrument**: SPY common shares only. Long on an upside break, short is
   NOT taken (long-only; downside breaks are recorded as abstentions) so the
   arm cannot be hurt by hard-to-borrow or short-availability artifacts.
2. **Signal**: identical to the research definition. Opening range = first 15
   one-minute bars (09:30–09:44 ET). From minute 19 to 85, on every 5th
   minute, if the 1-minute close exceeds the range high, the signal fires
   once for the day. Close below the range low = abstention record.
3. **Entry**: market order for a fixed notional of `floor($7,000 / price)`
   whole shares, submitted within 60 seconds of the signal close. If not
   filled within 5 minutes, cancel and record an abstention. One entry per
   day maximum, enforced by a client order ID derived from the session date
   (this also guards against the double-entry defect observed in the options
   arm on 2026-11-25, which must be fixed before activation).
4. **Exit**: market order 120 minutes after the entry fill, or 15:55 ET,
   whichever is earlier. No stop, no target — matching the researched policy.
   A safety flatten at 15:55 ET always applies.
5. **Evidence**: every decision and fill goes to the existing forward ledger
   (`strategy_decision`, `order_submitted`, `account_activity`) under
   candidate IDs `SPY-SHARES:<date>` so the arm can be audited independently
   of the options arm.

## Pre-registered evaluation

- **Sample**: first 60 completed trades (approximately one quarter at the
  historical ~80% breakout frequency). No interim rule changes; a bug fix
  that alters behaviour restarts the count.
- **Primary metric**: mean net bps/trade from exact paper fills (entry fill
  to exit fill), costs included, computed by ledger audit only.
- **Expectations set in advance**: research predicts +2.0 bps/trade. The arm
  is *consistent* if the 60-trade mean is above 0 bps, *failed* if below
  −2 bps, and *inconclusive* in between (60 trades cannot statistically
  separate +2 bps from 0; the arm mainly tests execution and protocol
  fidelity, which is why the thresholds are loose and asymmetric).
- **Stop conditions**: any unintended duplicate order, any overnight
  position, or any options order under this arm's candidate IDs halts the
  arm immediately pending review.

## Explicitly out of scope

- Live (non-paper) trading, leverage, or margin shorting.
- Any change to the frozen options forward protocol or its review date.
- Promotion: paper results here feed the scheduled review; they do not
  authorize anything by themselves.
