# Day Trader 11 Lab

An isolated, offline evaluation of [Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) at commit `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd`. The pinned MIT-licensed snapshot is in `vendor/`, including its license, fixtures, and tests. This lab does not import Oracle or connect to a broker.

## Run

From this directory, with Python 3.10+:

```bash
python3 run_lab.py
```

This executes the vendor's offline tests and our timing/cost/collector tests, then writes `results/validation.json`, individual SPY trades in `results/spy_orb.json`, and the visual `results/decision_map.svg`. No API keys or network calls are needed for this command. The broker component is tested by mocked unit tests only. Do not run `vendor/trader-broker/ticket.py` with a live connector as part of this evaluation.

`FORWARD.md` explains the optional read-only public and Alpaca **paper** collectors, per-component event capture, alert-condition recording and exact-order fill audit. The optional `forward_capture.py` commands can use network access, but `run_lab.py` never does. Forward runtime files stay local and are not bundled when the archive is updated.

## Eleven-part coverage

| Component | What we can test now | What needs forward data |
| --- | --- | --- |
| Scanner | Vendor fixture tests; SPY opening-range signals from 1-minute bars | Wider symbol universe with point-in-time membership |
| News | Vendor archived-headline tests | Timestamped headlines with observed availability and revisions |
| Entry | Vendor timing tests; SPY entry at next minute open | Actual quote at order arrival |
| Exit | Vendor plan tests; SPY stop-first replay and gap-through-stop | Option bid path, stop overshoot and broker execution |
| Time Machine | Vendor 10,000-path TSLA fixture tests | Prospective calibration of probabilities on future decisions |
| Risk | Vendor rule tests; $50 planned-loss sizing | Broker buying power and account-state snapshots |
| Budget | Vendor share-sizing tests; fixed $5,000 capital in SPY replay | Account-size and fees from the intended paper account |
| Broker | Mocked vendor ticket tests only | Paper order IDs, partial fills, cancel and fee reconciliation |
| Alerts | Vendor alert tests | Alert delivery time and response outcome |
| Analyst | Vendor XBRL fixture tests | Publication timestamps, earnings and event controls |
| Pelosi | Vendor archived filing tests | Filing publication timestamps and lag-aware outcome study |

The vendor suite tests behavior against fixtures; its 10,000 paths resample historical bars and are **not 10,000 independent trades**. This lab does not claim that all eleven parts improve returns. The decision map distinguishes historical models, observed forward events and absent evidence; its three trade cards are retrospective examples, not broker fills.

## Frozen SPY experiment

Input: `data/spy_1min.csv`, 195,480 one-minute OHLCV rows dated 2024-03-11 through 2026-03-13. The file's original label is preserved by its SHA-256 in the report. Timestamps are interpreted as UTC bar starts, converted to New York time. We use only 390-minute regular sessions, excluding six incomplete sessions. The source's corporate-action adjustment and quote provenance have not been independently verified.

The rule is fixed before evaluating the holdout: first 15-minute range; first completed post-range 5-minute close above the range high between 09:50 and 11:00 ET; enter at the next minute's open; stop at range midpoint; target 1R from the *actual modeled entry*; close at 15:55 ET. Within one minute a touched stop wins a tie with a target, and a gap through the stop fills at the worse open. Only one long SPY share position is considered per day. No overnight positions. The rule resembles the vendor's ORB example but this is an independent minute-resolution research implementation, not a claim of byte-for-byte equivalence.

Size uses an initial $5,000 account, at most $50 planned loss per trade including assumed 5 bps per side and $1 per side, and available cash. Sizes are frozen across all cost scenarios. This is a one-trade-at-a-time fixed-capital experiment, not a compounded equity curve. The actual loss may exceed $50 on a gap. Costs are hypothetical bps on the underlying on each side, with $1 per side at 5/10/20 bps; 0 bps also has no fixed fee. These are sensitivity assumptions, not measured execution costs.

The 2024-2025 sessions are the development window; 2026-01-01 through 2026-03-13 is a later date holdout for this run. The rule was chosen after this historical period, so this is **not prospective out-of-sample evidence**; future sessions are required. The data cannot backtest the other ten pieces' effect on profitability or infer an options strategy's P&L. A positive underlying result is not a valid option entry rule without observed options quotes, bid/ask depth, fees, and fill outcomes.

## Initial result

| Cohort | Complete sessions | Trades | No-cost P&L | 5 bps/side + $1/side | 10 bps/side + $1/side |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 449 | 263 | +$181.03 | −$1,577.35 | −$2,809.74 |
| Date holdout | 49 | 28 | +$118.04 | −$72.57 | −$207.18 |

The holdout loses money under the illustrative 5 bps per side plus $2 round-trip fee assumption. A 2,000-draw session bootstrap of mean net P&L per session gives a 95 % interval of **−$4.014 to +$0.968**; that includes zero. The retrospective result does not establish either a positive or a negative edge. The next useful experiment is to collect future candidate snapshots and option quotes, then compare the same frozen entries to Oracle's baseline with actual after-cost fills. Keep this lab paper-only until that evidence exists.
