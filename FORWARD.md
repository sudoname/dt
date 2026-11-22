# Forward paper evidence collection

The `forward_capture.py` collectors remain read-only. The separate [PAPER.md](PAPER.md) service can place **paper-only** orders when explicitly enabled, and can deliver health alerts to an optional HTTPS webhook. No live brokerage endpoint or implied fill is enabled. Start the offline lab with `python3 run_lab.py`; the graphic is `results/decision_map.svg` (a PNG preview is included). The forward database is created only when you run a collector or paper service. It contains private account activity and research decisions.

On your Windows machine, work from `C:\Users\yomi\dt\` and use `python` wherever these examples show `python3`. The ZIP extracts directly into that directory.

## 1. Start observing public data

```bash
python3 forward_capture.py poll-public --symbols SPY
python3 forward_capture.py status
```

The first command archives completed 1-minute Yahoo bars and first-seen Yahoo RSS headlines. Repeat at a modest interval during market hours (for example, every five minutes). Historical bars returned on the first poll retain **the poll time as `observed_at`**. A bar's exchange time is `source_at`; it must never be treated as proof that the lab saw the bar then. Headline `pubDate` is text in the raw payload; `first_seen_at` is the observation time. Yahoo feeds are unofficial and may lag, fail, or revise.

## 2. Record every decision component

Each component's own JSON output can be archived without changing its logic:

```bash
python3 forward_capture.py record --component scanner --kind watchlist \
  --candidate-id SPY:2026-11-23 --source vendor-scanner --file path/to/scanner.json
python3 forward_capture.py record --component timemachine --kind forecast \
  --candidate-id SPY:2026-11-23 --source vendor-timemachine --file path/to/timemachine.json
```

Use `record` for `news`, `entry`, `exit`, `budget`, `risk`, `broker`, `alerts`, `analyst`, and `pelosi` as well. The full component list is checked by the CLI. Each row has a stable `candidate_id`, capture time, optional source publication time, raw JSON payload and hash. `--event-id` allows duplicate-safe re-imports. The `record` command timestamps receipt **now**; importing a historical file today does not make it available to past decisions. A later analysis should join only rows observed before the decision. Historical disclosures and news must retain their first-observed time.

For an alert condition check, first record an `exit` event of kind `plan` containing `{"symbol":"SPY","stop":<price>,"target":<price>}` under the same candidate ID, then run:

```bash
python3 forward_capture.py check-alerts
```

The output is `condition_observed`, not `delivered` or `filled`. It refuses to use a bar whose start preceded the plan's observed time. It checks stop first when the same minute reaches both levels. Record actual delivery and response separately if you later add a notification channel.

## 3. Archive paper broker evidence

Fill the blank `.env` in the project root with the **new Alpaca paper account** key and secret. The file is gitignored; `.env.example` lists only the key names and is safe to commit. Keep the filled file private (`chmod 600 .env` on Unix). The collector reads it automatically without printing credentials. Alternatively supply the two variables in the process environment:

```bash
export ALPACA_API_KEY=... ALPACA_SECRET_KEY=...
python3 forward_capture.py poll-paper
python3 forward_report.py
```

`poll-paper` calls only `GET https://paper-api.alpaca.markets/v2/account` to lock the account ID and `GET .../v2/account/activities` with a seven-day overlap and duplicate-safe activity IDs. Changing keys to a different paper account fails until a separate evidence ledger is used. On outages exceeding seven days, run `poll-paper --after 2026-11-01T00:00:00Z`. Pagination failures abort instead of claiming a complete page set. This collector cannot create a decision-to-order link retroactively. If the paper order is placed outside this lab, record a JSON `broker` event of kind `order_link` under the exact candidate ID containing `{"account":"paper","symbol":"<OCC symbol>","entry_order_ids":["..."],"exit_order_ids":["..."]}`. The `forward_report.py` audit requires exact entry and exit fills, equal quantities, matching symbol and explicit order-linked fee rows for both sides before it calls P&L after fee. Otherwise it separates fee unknown and unresolved. It never matches by symbol and approximate time.

## 4. Review evidence and visuals

```bash
python3 forward_report.py --out results/forward_audit.json
python3 render_decision_map.py --out results/decision_map.svg
python3 run_lab.py
```

The map colors a node teal only after its own forward event is archived; purple means a price-only historical model exists, and gray means no evidence. The three example trade cards always remain labeled retrospective models. The graphic must not be read as a live broker outcome. Store the forward SQLite and account activity backups privately; do not upload them with the project archive.

The SVG and PNG are static public assets. The project has a GitHub repository and `dt.lasgidi.ng` dashboard; keep only selected static assets public. `.gitignore` protects `.env`, forward SQLite, and account audit output from routine commits. Check `git status` before every push and keep broker credentials and raw activity files outside the website's published directory.

## Missing for a full 11-component edge test

The current runner has deterministic fixture coverage for all 11, plus an SPY price-only ORB replay. To measure each component's *incremental trading value*, freeze an ablation matrix before future decisions: baseline ORB; add news; add analyst/disclosure timing; add Time Machine gate; add budget/risk/alert changes. Evaluate the **same future opportunities** with abstentions and unresolved fills retained. Use exact paper fills after fees for absolute P&L and paired per-session improvement. Paper fills do not establish live fill quality. The lab supplies capture and audit infrastructure, but it does not manufacture a profitable outcome from the historical minute file.
