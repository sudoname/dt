# Day Trader 11 Lab

An isolated offline evaluation of [Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) at commit `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd`, plus an optional separate Alpaca **paper-only** forward service. The pinned MIT-licensed snapshot is in `vendor/`, including its license, fixtures, and tests. The offline runner does not import Oracle or connect to a broker.

## Run

On Windows, extract the ZIP **into `C:\Users\yomi\dt\`**. The archive has no enclosing `day-trader-11-lab` directory. Your files should be `C:\Users\yomi\dt\run_lab.py`, `C:\Users\yomi\dt\.env`, `C:\Users\yomi\dt\vendor\`, and so on. From that directory, with Python 3.10+:

```bash
python run_lab.py
```

On Linux/macOS, use `python3 run_lab.py` from the extracted directory.

This executes the vendor's offline tests and our timing/cost/collector tests, then writes `results/validation.json`, individual SPY trades in `results/spy_orb.json`, and the visual `results/decision_map.svg`. No API keys or network calls are needed for this command. The broker component is tested by mocked unit tests only. Do not run `vendor/trader-broker/ticket.py` with a live connector as part of this evaluation.

`FORWARD.md` explains the optional read-only collectors and exact-order fill audit. [PAPER.md](PAPER.md) describes the Alpaca paper-only SPY **call/put** service: the frozen opening-range baseline and a neural directional challenger evaluated on the same opportunities in one paper account. Each strategy owns exact entry/exit order IDs and virtual quantities even when both buy the same contract. `paired_report.py` gates promotion on complete after-fee results and forward evidence. The service also includes dynamic option trailing exits, risk limits, health monitoring, alerts, and process installation. It observes by default; paper order submission requires `PAPER_ORDERS_ENABLED=1` in the private server environment. The three later SPY **share** trading scripts were removed because they do not implement this options strategy. `run_lab.py` never calls a broker. Forward runtime files remain private.

The frozen 60-minute/10-bps neural paper arm now uses its SPY target to gate
entry and exit at the predicted price or forecast deadline. The
[price-only target check](results/nn_target_eval.json) selects six of 48
historical breakouts and establishes no option profit. The
[four-way neural sweep](results/nn_horizon_threshold_sweep.md) compares
30/60-minute forecasts with ±5/±10-bps movement labels on identical SPY
breakout sessions. It is underlying-only exploratory research. No variant is
promoted into the paper service.

The [paper experiment guide](PAPER.md#four-profitability-evidence-improvements)
also covers the independent multi-contract quote collector, a first-breakout
logistic versus MLP benchmark, a quote-aware research-only option selector,
and the fee-linked forward promotion gate. The collector now follows option
quotes through the 15:45 ET exit boundary; the shadow report replays
trailing exits and missed limits, and `execution_quality.py` compares paper
fills with quotes without blending either into live P&L. The frozen
`forward_protocol.json` defines the future cohort and review date. The historical benchmark found no
promotable challenger; future option quotes and broker fills are needed.

The public [dashboard](index.html) now separates the SPY share replay from
the first-breakout logistic/MLP comparison and the paper-option evidence gate.
`python dashboard_data.py` regenerates `results/dashboard_data.json` from the
published research artifacts and, when present, private reports. It exports
only aggregate counts, protocol dates and status; raw sessions, contracts,
orders, quote paths, account details and monetary paper outcomes remain private.
The current public snapshot has no verified paper collector or fill data, so
it displays dashes and a blocked promotion rather than fabricated zeros.
This is a static published snapshot: deploying `index.html` and its JSON is
separate from collecting server data.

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
| Broker | Mocked vendor tickets; separate paper service records real paper order IDs, partial fills and cancels | Broker fill and fee reconciliation over future sessions |
| Alerts | Vendor alert tests; paper health probe and optional webhook | Alert response and delivery outcomes over future sessions |
| Analyst | Vendor XBRL fixture tests | Publication timestamps, earnings and event controls |
| Pelosi | Vendor archived filing tests | Filing publication timestamps and lag-aware outcome study |

The vendor suite tests behavior against fixtures; its 10,000 paths resample historical bars and are **not 10,000 independent trades**. This lab does not claim that all eleven parts improve returns. The decision map distinguishes historical models, observed forward events and absent evidence; its three trade cards are retrospective examples, not broker fills.

## Research studies

The [study registry](studies/REGISTRY.md) records the hypotheses, evidence and multiple-testing rule. The [execution cost comparison](results/research/empirical_costs.md), [short-premium quote comparison](results/research/short_premium_quotes.md) and [multi-symbol ORB report](results/research/multi_symbol_orb.md) include reproduction commands and evidence coverage.

### Fetch the requested Alpaca SIP basket

From this research checkout on the server, run the command below with the path to the existing private environment file. The downloader also reads the standard Alpaca process-environment variables. It requests raw, as-traded one-minute bars for SPY and the six requested tickers using the historical market-data endpoint. It keeps the timestamps in the frozen benchmark’s regular-session calendar, including early closes. Individual missing bars remain absent and appear in the monthly coverage report.

```bash
python fetch_sip_basket.py --env-file /etc/dt11-paper.env
python multi_symbol_orb.py --directory archives/sip_basket --out archives/sip_basket/replay.json
```

`archives/sip_basket/` is private and ignored by Git. A successful fetch produces seven CSVs, a source and content-hash manifest, and monthly coverage. Use `--out` for a new acquisition directory on subsequent fetches.

### Seven-symbol SIP replay

The uploaded Alpaca SIP archive covers March 11, 2024 through March 13, 2026. Its seven parsed CSV hashes and monthly coverage counts matched the manifest and coverage report. SPY, AAPL, NVDA, AMD and QQQ each contain all 195,480 reference minutes. SNAP is missing 14 and BP is missing 81. Each sleeve uses $5,000 and the frozen share rule.

The holdout generated 122 trades across 245 tradable symbol-days. Pooled P&L was +$369.67 before costs and −$411.13 at the assumed 5 bps plus $1 per side. The date-clustered 95% interval for mean net P&L was −$4.533 to +$1.218 per tradable symbol-day. All five eligible symbols lost money under that assumption. Across the holdout, SNAP’s trailing median close ranged from $7.235 to $7.875 against the $10 minimum. BP had 43–53 complete sessions in its trailing 60 against the required 55. The basket shows no demonstrated after-cost edge. [Cohort and symbol results](results/research/multi_symbol_orb.md)

### Relative volume and historical quote comparison

The registered filter keeps a frozen breakout when cumulative volume through the signal exceeds its same-time median over the preceding 20 complete sessions. The holdout kept 64 of 122 trades. At the assumed 5 bps plus $1 per side it lost $271.32, compared with a $411.13 baseline loss. Retained trades averaged 7.10 bps of gross continuation to the frozen exit and skipped trades averaged 8.50 bps. The uploaded SIP bars provide no equity bid/ask observations. [Paired study](results/research/orb_relative_volume.md) · [Registered protocol](studies/orb_relative_volume_protocol.json)

Run from the research checkout. The first command runs on the server with historical SIP access. It reads the committed baseline trades, fetches the entry and exit windows for both arms, and saves a private JSON bundle. Completed trades are cached under the output filename plus `.parts/` for retries. The second command runs wherever the verified seven-symbol basket and quote bundle are available.

```bash
python3 orb_sip_quotes.py --env-file /var/www/dt.lasgidi.ng/.env --out "$HOME/orb_rvol_sip_quotes.json"
python3 orb_relative_volume.py --directory archives/sip_basket --quotes "$HOME/orb_rvol_sip_quotes.json" --out archives/rvol_quote_replay.json
```

Omit `--quotes` to reproduce the bar-only result. Stock quote sizes from Alpaca are in shares beginning November 3, 2025. Before that date the seven names used 100-share round lots. Reported quote P&L models the displayed ask and bid at the frozen size, with $1 per side assumed. [Historical quote schema](https://docs.alpaca.markets/us/reference/stockquotesingle-1)

## Frozen SPY experiment

Input: `data/spy_1min.csv`, 195,480 one-minute OHLCV rows dated 2024-03-11 through 2026-03-13. The file's original label is preserved by its SHA-256 in the report. Timestamps are interpreted as UTC bar starts, converted to New York time. We use only 390-minute regular sessions, excluding six incomplete sessions. A second-source check compared the opening and closing 30 minutes on 24 complete sessions, eight per year. Of 192 OHLC values, 178 matched exactly and 187 were within $0.01. The largest difference was the March 4, 2026 opening-window close, $0.057 higher in the frozen CSV. These prices corroborate the sampled bars. The adjustment policy and original upstream feed remain unverified because neither dataset documents enough lineage to distinguish adjustment from trade-filter differences. The report gives every signed difference. [Verification results](results/research/spy_source_check.json) · [Pinned comparison source](https://huggingface.co/datasets/syncster-data/historical-market-data/tree/eff0dac55d843b3b83caec819efa213021a3e3e5)

Using raw Alpaca SIP for the same 24 sessions, 188 of 192 half-hour OHLC values matched exactly and 191 were within one cent. The remaining difference was the March 4, 2026 opening-window close, $0.057 higher in the frozen file. The original CSV’s adjustment history and feed lineage remain unverified. Reproduce with `python verify_spy_bars.py --reference-sip-csv archives/sip_basket/SPY_1min.csv`. [Alpaca SIP differences by session](results/research/spy_sip_source_check.json)

Reproduce with `python -m pip install duckdb==2.0.0` and `python verify_spy_bars.py`. The check queries SPY only and writes the comparison results. It also accepts a local reference Parquet with UTC minute-start timestamps via `--reference-parquet`.

The rule is fixed before evaluating the holdout: first 15-minute range; first completed post-range 5-minute close above the range high between 09:50 and 11:00 ET; enter at the next minute's open; stop at range midpoint; target 1R from the *actual modeled entry*; close at 15:55 ET. Within one minute a touched stop wins a tie with a target, and a gap through the stop fills at the worse open. Only one long SPY share position is considered per day. No overnight positions. The rule resembles the vendor's ORB example but this is an independent minute-resolution research implementation, not a claim of byte-for-byte equivalence.

Size uses an initial $5,000 account, at most $50 planned loss per trade including assumed 5 bps per side and $1 per side, and available cash. Sizes are frozen across all cost scenarios. This is a one-trade-at-a-time fixed-capital experiment, not a compounded equity curve. The actual loss may exceed $50 on a gap. Costs are hypothetical bps on the underlying on each side, with $1 per side at 5/10/20 bps; 0 bps also has no fixed fee. These are sensitivity assumptions, not measured execution costs.

The 2024-2025 sessions are the development window; 2026-01-01 through 2026-03-13 is a later date holdout for this run. The rule was chosen after this historical period, so this is **not prospective out-of-sample evidence**; future sessions are required. This historical share replay is long-only and does **not** test the new call/put paper strategy or its option-bid trailing exits. The data cannot backtest the other ten pieces' effect on profitability or infer an options strategy's P&L. A positive underlying result is not a valid option entry rule without observed options quotes, bid/ask depth, fees, and fill outcomes.

## Initial result

| Cohort | Complete sessions | Trades | No-cost P&L | 5 bps/side + $1/side | 10 bps/side + $1/side |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 449 | 263 | +$181.03 | −$1,577.35 | −$2,809.74 |
| Date holdout | 49 | 28 | +$118.04 | −$72.57 | −$207.18 |

The holdout loses money under the illustrative 5 bps per side plus $2 round-trip fee assumption. A 2,000-draw session bootstrap of mean net P&L per session gives a 95 % interval of **−$4.014 to +$0.968**; that includes zero. The retrospective result does not establish either a positive or a negative edge. The next useful experiment is to collect future candidate snapshots and option quotes, then compare the same frozen entries to Oracle's baseline with actual after-cost fills. Keep this lab paper-only until that evidence exists.

## Profitability-first strategy tournament

`profitability_tournament.py` adds a separate comparison of the frozen ORB
direction, logistic/ridge, LightGBM and the small MLP on the exact same
first-breakout sessions. It preserves the chronological 2024 training, 2025
validation and 2026 holdout split. Every abstention remains a zero, every
selected historical direction pays the configured round-trip bps assumption,
and the report includes drawdown plus a deterministic session-bootstrap lower
bound.

```bash
python -m pip install -r requirements-train.txt
python profitability_tournament.py --csv data/spy_1min.csv
```

The generated `results/research/profitability_tournament.json` is an
**underlying directional proxy**, not option P&L. It cannot promote a model.
`profitability_protocol.json` explicitly leaves the November 24, 2026
forward cohort unchanged.

Frozen research artifacts may also paper trade from the existing service by
setting `PAPER_RESEARCH_MODELS` to a comma-separated list of their JSON paths
and enabling `PAPER_ORDERS_ENABLED=1`. Install
`requirements-research-paper.txt` when a LightGBM arm is enabled.
Each strategy receives a unique candidate, immutable decision row, broker
client order IDs, virtual quantity, entry/exit fills and fee-linked outcome.
The service still serializes submissions and reconciles the sum of strategy
quantities to the broker's net contract position.

`python strategy_report.py` produces the private per-strategy audit.
Abstentions and confirmed missed fills are zero; unresolved or fee-unknown
outcomes block complete P&L. New arms remain paper-only and require frozen
artifact hashes and a future protocol before their evidence can support
promotion.

