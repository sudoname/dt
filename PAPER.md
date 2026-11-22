# Alpaca paper trading service

`paper_service.py` is a separate, continuously running SPY options paper experiment. It **only** uses `https://paper-api.alpaca.markets` for broker operations and `https://data.alpaca.markets` for market data. It does not connect to a live brokerage host. `run_lab.py` and the historical results remain offline.

## Strategy and data

- Poll completed Alpaca SPY one-minute bars (IEX by default) and latest SPY bid/ask every 15 seconds. A missing opening minute prevents a signal. The first completed five-minute close above the first 15-minute range, between 09:50 and 11:00 ET, creates the day's candidate. If it is discovered more than 65 seconds late, abstain.
- Choose the closest-strike standard SPY call expiring 1–7 calendar days later. Collect its two-sided option quote, feed name, and source timestamp in the private SQLite ledger. The default free **indicative** option feed modifies quotes and delays trades; it is not OPRA execution evidence. A quote older than 30 seconds (configurable) blocks a paper entry. A subscription can use `PAPER_OPTION_FEED=opra`.
- Enter one contract with a day limit buy bounded by the observed ask plus $0.02, subject to the $200 maximum premium, 20% maximum spread, broker buying power, daily $100 equity decline limit, and one candidate per day. A limit order that does not fill is a missed opportunity, not a profitable trade.
- Stop: midpoint of the first 15-minute range. Target: 1R of the **observed SPY quote midpoint** at decision time. When a completed bar touches either, send a market sell for the broker-reported available long quantity; at 15:45 ET, request a flat position. A price trigger is not a guaranteed execution price. The paper option strategy differs from the share-price historical replay, so compare only after collecting same-time option opportunities and actual fills.

On each cycle the service polls the paper account, market clock, positions, open orders, and exact order IDs. It persists a unique client order ID **before** posting an order. If the request outcome is uncertain or a saved ID cannot be found at Alpaca, it halts order submission for that cycle and alerts for manual reconciliation. It never retries that uncertain order automatically. It cancels an unfilled entry after 90 seconds, waits for broker confirmation, and manages partially filled positions. It attempts up to three market exits for a remaining position; it never sells more than the broker's available whole contracts. Previous-day positions are treated as urgent exits when the market reopens. A foreign order or position in this dedicated account blocks trading.

The service records candidate, risk decision, quote, broker snapshot, order status, and account activities in `data/forward_evidence.sqlite`. `forward_report.py` reconciles fills and linked orders; paper regulatory fees may be absent, so a fill-backed gross amount must not be called after-cost P&L when fees are unknown. Alpaca paper fills do not establish real-world queue or slippage quality. **No profitable edge is claimed.**

## Configuration

Use the paper account credentials already installed on the server. They can be process environment variables or a private `.env` file in the project root. Only `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` are required; `ALPACA_PAPER_ENDPOINT` must be exactly `https://paper-api.alpaca.markets` if set. Set `PAPER_EXPECTED_ACCOUNT_ID` to the account ID if available; the ledger also pins the first account ID it observes. Never publish `.env`, `/etc/dt11-paper.env`, the SQLite file, or the webhook URL.

The checked-in `.env.example` documents all settings. The important switch is `PAPER_ORDERS_ENABLED=0` by default: this records prospective candidates, quotes, and broker snapshots but places no orders. When you intend to run the paper experiment, set `PAPER_ORDERS_ENABLED=1` in the server's private environment. No code path can be configured to use the live trading host. With only delayed or stale option quotes the service records an alert and abstains.

Install Python 3.12 and `python -m pip install -r requirements.txt` (`tzdata` supplies IANA zones on Windows). Run `python paper_service.py --once` for a single observed cycle, then `python -u paper_service.py` for the persistent 15-second loop. Use `python paper_status.py` as a read-only health probe: exit 0 means the last successful cycle was within 90 seconds; exit 1 means missing/stale heartbeat or an error. `python forward_report.py` writes the private fill audit; `python forward_capture.py status` shows component event counts.

For Linux, edit `deploy/dt11-paper.service` and `deploy/dt11-paper-watchdog.service` to the actual non-root account, install path and Python venv; copy the two units and the watchdog timer into systemd and enable the service and timer. The service restarts after failure; the separate timer detects a stopped process every minute. Set `PAPER_ALERT_WEBHOOK_URL` only if you want remote delivery. For Windows, run `deploy/install_windows_task.ps1` in PowerShell to install an at-logon persistent task and an independent once-a-minute watchdog task. Both probes exit 1 when unhealthy. Webhook failures are logged and retried by the next watchdog cycle. There is no health endpoint or broker data exposed on the public website.

## Operational checks

1. Confirm the account ID and `PAPER_ORDERS_ENABLED=0`, then run one observed cycle during a regular trading session. Review the private `entry/candidate`, `scanner/option_quote`, and `risk` events.
2. Set `PAPER_ORDERS_ENABLED=1` in the **paper** service environment. Check that only this service owns the dedicated paper account. Verify `paper_status.py` stays healthy and logs show a bounded limit order or a recorded abstention.
3. Inspect broker orders, fills, positions, expiry/assignment activities and the exact-order audit each session. If an order outcome is uncertain, reconcile its client order ID with Alpaca before resuming. If a position persists past 15:45 ET, investigate the alert and broker account immediately; no stop or market order guarantees a fill.

Systemd and the Windows scheduled task are templates. This repository does not contain server credentials or evidence that the process has been installed and started on your server.
