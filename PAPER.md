# Alpaca paper trading service

## Paired directional experiment

The original SPY opening-range breakout (ORB) is the frozen baseline. A small
neural network is an additional challenger on the **same opening-range
opportunity**. It uses only completed SPY minute bars at that decision to predict
the SPY price 60 minutes later and probabilities for an up, flat, or down move.
The challenger buys a call or put only when its highest class is directional,
the up/down probability margin is at least 0.10, and its **predicted SPY price**
is at least 10 bps in that same direction from both the signal close and
the current underlying entry midpoint. Otherwise it records an explicit
abstention. It may disagree with the baseline and choose a different contract.
The entry plan freezes the predicted SPY target, model hash, and the signal's
60-minute deadline. On a fresh SPY quote reaching the target, or at that
deadline even without a quote, the neural arm requests a market sell of only
its own option quantity. The existing option-bid hard stop, trailing stop,
profit target, protective exits, and 15:45 ET flat rule take precedence.
This is an **underlying target**, not a predicted option sale price or profit.

Both arms use **one dedicated Alpaca paper account**. They may buy the same
contract at different times. Each reserved entry and exit has its own broker
client order ID and candidate ID. The service checks that the broker's net
contract position equals the sum of the two strategies' filled quantities,
and each stop uses its strategy's own entry fill price. An unresolved inventory
discrepancy halts the cycle. Entries are serialized until the preceding order
settles; an entry delayed past the 65-second signal freshness window abstains.
Each arm is limited to one option contract, so simultaneous positions may use
up to twice `PAPER_MAX_PREMIUM`; the shared account buying power and daily
loss cap also apply.

`models/spy_mlp_60m.json` is frozen: 2024 training, 2025 calibration and
validation, January–March 2026 holdout. The published
`results/nn_spy_validation.json` reports 41.8% directional accuracy against
44.2% for the holdout majority class, and 24.22 bps 60-minute return MAE
against a 25.56 bps zero-return reference. The model is a research challenger
with old training coverage, **not evidence of a profitable option strategy**.
The 10th–90th price interval derives from 2025 residuals, with only 77.0%
observed coverage in that holdout.
On first opening-range breakouts specifically, it selected 16 of 48 holdout
sessions and matched the forward SPY direction in 7 of 16, identical to the
baseline on those 16 sessions. These are underlying-only diagnostics, not
options returns. The stricter [target-aware historical check](results/nn_target_eval.json)
selects 6 of 48 breakouts, with 4/6 correct 60-minute directions (the ORB also
gets 4/6). SPY's minute high/low touches the predicted target on 5/6; those
touches do not establish executable option fills or profits. The historical
check proxies the unavailable entry quote with the signal close. Rebuild with
`python -m pip install -r requirements-train.txt` and
`python nn_forecast.py --csv data/spy_1min.csv`, and review the new frozen
artifact before deploying it. Changing an artifact mid-experiment invalidates
the single-model promotion gate.

`python paired_report.py` writes the private same-session comparison.
The neural arm can be called eligible only after at least 60 complete matched
sessions and 100 exact entry fills across the arms, a single model artifact,
no unresolved sessions, and **positive absolute neural after-fee P&L** plus
positive paired improvement with positive 95% session-bootstrap lower bounds.
Abstentions and unfilled entries count as zero. Missing fees or fills block the
gate. The report does not claim live profitability and never changes allocation
or enables live trading. The current model does not qualify for promotion.

A fixed [30/60-minute by 5/10-bps research sweep](results/nn_horizon_threshold_sweep.md)
also found no improvement on the same 48 historical breakout sessions. These
exploratory artifacts live under `models/research/` and do not replace the
paper service's frozen model.

`paper_service.py` is a separate, continuously running SPY options paper experiment. It **only** uses `https://paper-api.alpaca.markets` for broker operations and `https://data.alpaca.markets` for market data. It does not connect to a live brokerage host. `run_lab.py` and the historical results remain offline.

## Strategy and data

- Poll completed Alpaca SPY one-minute bars (IEX by default) and latest SPY bid/ask every 15 seconds. A missing opening minute prevents a signal. The **first** completed five-minute close above the first 15-minute high selects a **call** for the baseline; the first close below its low selects a **put**. The signal window is 09:50–11:00 ET. If discovered more than 65 seconds late, abstain.
- Choose the closest-strike standard SPY call or put matching that direction, expiring 1–7 calendar days later. Collect its two-sided option quote, feed name, and source timestamp in the private SQLite ledger. The default free **indicative** option feed modifies quotes and delays trades; it is not OPRA execution evidence. A quote older than 30 seconds (configurable) blocks a paper entry. A subscription can use `PAPER_OPTION_FEED=opra`.
- Enter up to one contract per arm with a day limit buy bounded by the observed ask plus $0.02, subject to the $200 per-arm maximum premium, 20% maximum spread, broker buying power, shared daily $100 equity decline limit, and one opportunity per day. A limit order that does not fill is a missed opportunity, not a profitable trade.
- Manage each **long option**, using its observed bid and that arm's own broker entry fill price. The initial hard stop is 25% below the fill. When the peak observed bid reaches +10%, activate a 20% trail from that peak. At +20%, tighten the trail to 10%; the persisted stop never moves down. At a bid of +50%, take profit. A stop or target triggers a paper **market sell to close** for only that arm's filled, unsold quantity, never more than the broker reports available; at 15:45 ET, request a flat position. The neural arm also requests an exit on the frozen SPY target or 60-minute deadline. If an open position has stale quotes, missing entry cost, or stale underlying bars, request a protective market exit. The decision, peak, stop, and bid are archived before an order is submitted. Thresholds are configurable and frozen per entry, but are **research assumptions, not optimized or validated for profitability**.

Alpaca does not provide a native option trailing-stop order in this service: the process evaluates the trail on each fresh quote, so a stopped process or fast price gap can cross the threshold before a sell fills. The independent watchdog alerts on a missing heartbeat; it cannot guarantee an exit. Market sells can fill below the observed bid. The option strategy differs from the share-price historical replay, so compare it only after collecting same-time option opportunities and actual fills.

On each cycle the service polls the paper account, market clock, positions, open orders, and exact order IDs. It persists a unique client order ID **before** posting an order. If the request outcome is uncertain or a saved ID cannot be found at Alpaca, it halts order submission for that cycle and alerts for manual reconciliation. It never retries that uncertain order automatically. It cancels an unfilled entry after 90 seconds, waits for broker confirmation, and manages partially filled positions. It attempts up to three market exits for a remaining position; it never sells more than the broker's available whole contracts. Previous-day positions are treated as urgent exits when the market reopens. A foreign order or position in this dedicated account blocks trading.

The service records candidate, risk decision, quote, broker snapshot, order status, and account activities in `data/forward_evidence.sqlite`. `forward_report.py` reconciles fills and linked orders; paper regulatory fees may be absent, so a fill-backed gross amount must not be called after-cost P&L when fees are unknown. Alpaca paper fills do not establish real-world queue or slippage quality. **No profitable edge is claimed.**

## Configuration

Use the paper account credentials already installed on the server. They can be process environment variables or a private `.env` file in the project root. Supply the paper key ID and secret as `ALPACA_API_KEY` / `ALPACA_SECRET_KEY` or the Alpaca-standard `APCA_API_KEY_ID` / `APCA_API_SECRET_KEY`. An account ID alone is not an API authentication key. `ALPACA_PAPER_ENDPOINT` must be exactly `https://paper-api.alpaca.markets` if set. Set `PAPER_EXPECTED_ACCOUNT_ID` to the account ID if available; the ledger also pins the first account ID it observes. Never publish `.env`, `/etc/dt11-paper.env`, the SQLite file, or the webhook URL.

The checked-in `.env.example` documents all settings. The important switch is `PAPER_ORDERS_ENABLED=0` by default: this records prospective candidates, quotes, and broker snapshots but places no orders. When you intend to run the paper experiment, set `PAPER_ORDERS_ENABLED=1` in the server's private environment. No code path can be configured to use the live trading host. With only delayed or stale option quotes the service records an alert and abstains.

Install Python 3.12 and `python -m pip install -r requirements.txt` (`tzdata` supplies IANA zones on Windows). Run `python paper_service.py --once` for a single observed cycle, then `python -u paper_service.py` for the persistent 15-second loop. Use `python paper_status.py` as a read-only health probe: exit 0 means the last successful cycle was within 90 seconds; exit 1 means missing/stale heartbeat or an error. `python forward_report.py` writes the private fill audit; `python forward_capture.py status` shows component event counts.

For Linux, edit `deploy/dt11-paper.service` and `deploy/dt11-paper-watchdog.service` to the actual non-root account, install path and Python venv; copy the two units and the watchdog timer into systemd and enable the service and timer. The service restarts after failure; the separate timer detects a stopped process every minute. Set `PAPER_ALERT_WEBHOOK_URL` only if you want remote delivery. For Windows, run `deploy/install_windows_task.ps1` in PowerShell to install an at-logon persistent task and an independent once-a-minute watchdog task. Both probes exit 1 when unhealthy. Webhook failures are logged and retried by the next watchdog cycle. There is no health endpoint or broker data exposed on the public website.

## Operational checks

1. Confirm the account ID and `PAPER_ORDERS_ENABLED=0`, then run one observed cycle during a regular trading session. Review the private `entry/candidate`, `scanner/option_quote`, and `risk` events.
2. Set `PAPER_ORDERS_ENABLED=1` in the **paper** service environment. Check that only this service owns the dedicated paper account. Verify `paper_status.py` stays healthy and logs show a bounded limit order or a recorded abstention.
3. Inspect broker orders, fills, positions, expiry/assignment activities and the exact-order audit each session. If an order outcome is uncertain, reconcile its client order ID with Alpaca before resuming. If a position persists past 15:45 ET, investigate the alert and broker account immediately; no stop or market order guarantees a fill.

The superseded `spy_orb_entry.py`, `spy_orb_monitor.py`, and `spy_orb_eod.py` share-order scripts were removed from the repository. Disable any existing server cron jobs that run them before starting this service. Systemd and the Windows scheduled task are templates. This repository does not contain server credentials or evidence that the process has been installed and started on your server.
