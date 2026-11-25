"""Daily post-market paper strategy digest with rule-based recommendations.

Private detail (exact after-fee dollars, candidate ids) goes only to Telegram.
The public artifact under results/daily/ carries counts, states and sanitized
recommendation text, matching the dashboard's publication rules.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from forward_capture import ET_ZONE, load_paper_env
from paper_status import status

ROOT = Path(__file__).resolve().parent
TELEGRAM_LIMIT = 4000
HEARTBEAT_MAX_AGE = 1200  # service cycles stop at 21:59Z; report runs ~22:10Z
SEVERITY_RANK = {"crit": 0, "warn": 1, "info": 2}
PRIVATE_MARKERS = re.compile(
    r"\$|pnl_after_fees|candidate_id|model_sha256|totals_after_order_fees")
DATE_FILE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else None


def _weekdays(start, end):
    """Weekdays d with start < d <= end (holiday-blind trading-day estimate)."""
    if end <= start:
        return 0
    count, day = 0, start
    while day < end:
        day += timedelta(days=1)
        if day.weekday() < 5:
            count += 1
    return count


def _candidate_date(candidate_id):
    parts = str(candidate_id).split(":")
    return parts[1] if len(parts) >= 2 else ""


def build_digest(report_date, strategies_report, paired, paper_health,
                 capture_health, *, now=None):
    now = now or datetime.now(timezone.utc)
    today_rows, cumulative = None, None
    stale_fee_unknown, unresolved_candidates = [], []
    if strategies_report and strategies_report.get("schema") == "dt-paper-strategy-report-v1":
        rows = strategies_report.get("decisions") or []
        today_rows = [{k: row.get(k) for k in ("strategy", "candidate_id", "action",
                                               "direction", "state", "reason",
                                               "pnl_after_fees")}
                      for row in rows if _candidate_date(row.get("candidate_id")) == report_date]
        cumulative = {name: dict(values) for name, values in
                      (strategies_report.get("strategies") or {}).items()}
        for row in rows:
            if row.get("state") == "fill_backed_fee_unknown" and \
                    _candidate_date(row.get("candidate_id")) < report_date:
                stale_fee_unknown.append(row["candidate_id"])
            if row.get("action") == "trade" and row.get("pnl_after_fees") is None:
                unresolved_candidates.append(row["candidate_id"])
    gate = None
    if paired and paired.get("paired_complete_sessions") is not None:
        sessions = paired.get("sessions") or []
        protocol = paired.get("protocol") or {}
        requirements = paired.get("requirements") or {}
        review = protocol.get("review_date")
        start = protocol.get("start_date")
        report_day = date.fromisoformat(report_date)
        gate = {
            "paired_complete_sessions": int(paired["paired_complete_sessions"]),
            "required_sessions": int(requirements.get("complete_sessions", 60)),
            "entry_fills": int(paired.get("entry_fills", 0)),
            "required_entry_fills": int(requirements.get("exact_entry_fills", 100)),
            "candidate_sessions": int(paired.get("candidate_sessions", 0)),
            "incomplete_capture_sessions": sum(
                1 for s in sessions if not s.get("capture_complete")),
            "review_date": review,
            "days_until_review": ((date.fromisoformat(review) - report_day).days
                                  if review else None),
            "trading_days_until_review": (_weekdays(report_day, date.fromisoformat(review))
                                          if review else None),
            "trading_days_elapsed": (_weekdays(date.fromisoformat(start) - timedelta(days=1),
                                               report_day) if start else None),
            "totals_after_order_fees": dict(paired.get("totals_after_order_fees") or {}),
            "promotion": paired.get("promotion", "blocked"),
        }
    return {
        "schema": "dt-daily-report-v1",
        "date": report_date,
        "generated_at_utc": now.isoformat(),
        "today": {"had_signal": bool(today_rows), "decisions": today_rows or []},
        "cumulative": cumulative,
        "gate": gate,
        "health": {"paper": paper_health, "capture": capture_health},
        "stale_fee_unknown": stale_fee_unknown,
        "unresolved_candidates": unresolved_candidates,
        "notes": ["Broker fees may post overnight; unresolved outcomes usually "
                  "resolve in the next report."],
    }


def recommendations(digest):
    found = []

    def add(rec_id, severity, text, public_text=None):
        found.append({"id": rec_id, "severity": severity, "text": text,
                      "public_text": public_text if public_text is not None else text})

    cumulative = digest.get("cumulative")
    gate = digest.get("gate")
    today = digest.get("today") or {}
    health = digest.get("health") or {}
    paper = health.get("paper") or {}
    capture = health.get("capture") or {}

    if cumulative is None or gate is None:
        missing = [name for name, value in (("strategy report", cumulative),
                                            ("paired report", gate)) if value is None]
        add("reports_missing", "crit",
            "Missing input report(s): " + ", ".join(missing) +
            ". Regenerate strategy_report.py / paired_report.py before trusting totals.")
    if paper and not paper.get("healthy"):
        add("service_stopped_early", "crit",
            "Paper service heartbeat is stale or unhealthy (last state: "
            f"{paper.get('last_state')!r}, last heartbeat: {paper.get('last_heartbeat')}). "
            "Check the per-minute cron entry and /var/log/paper-service.log.",
            "Paper service heartbeat was stale or unhealthy at report time; "
            "operations are investigating before trusting today's counts.")
    if capture and not capture.get("healthy"):
        add("capture_service_unhealthy", "warn",
            "Quote capture heartbeat is stale or unhealthy (last state: "
            f"{capture.get('last_state')!r}). Incomplete capture permanently "
            "disqualifies sessions from the promotion gate.",
            "Independent quote capture was stale or unhealthy at report time; "
            "affected sessions cannot count toward the promotion gate.")

    unresolved_total = sum(int(v.get("unresolved", 0)) for v in (cumulative or {}).values())
    if unresolved_total:
        names = sorted(n for n, v in cumulative.items() if v.get("unresolved"))
        ids = ", ".join(digest.get("unresolved_candidates", [])[:6])
        add("unresolved_outcomes", "warn",
            f"{unresolved_total} unresolved outcome(s) in {', '.join(names)} "
            f"(candidates: {ids}). Fees often post overnight; confirm resolution in "
            "tomorrow's report, and inspect paper_intents order status if an item "
            "stays unresolved for more than two sessions.",
            f"{unresolved_total} unresolved outcome(s) currently block exact P&L "
            "claims; broker fees typically post overnight and resolve in the next report.")
    if digest.get("stale_fee_unknown"):
        stale = ", ".join(digest["stale_fee_unknown"][:6])
        add("fee_unknown_blocker", "warn",
            f"Fill exists but the broker fee record is still missing for: {stale}. "
            "The activity backfill looks back only a few days - run reconciliation "
            "before the window closes.",
            "At least one past fill still lacks its broker fee record; "
            "reconciliation is needed before the lookback window closes.")

    for name, values in sorted((cumulative or {}).items()):
        trades = int(values.get("trades", 0))
        missed = int(values.get("missed_fills", 0))
        if trades >= 5 and missed / trades >= 0.30:
            add("missed_fill_rate_high", "warn",
                f"Strategy {name} missed {missed} of {trades} entries (>=30%). "
                "Consider reviewing PAPER_ENTRY_BUFFER and "
                "PAPER_ENTRY_ORDER_AGE_SECONDS at the protocol review - the "
                "forward protocol is frozen until then.")

    totals = (gate or {}).get("totals_after_order_fees") or {}
    delta = totals.get("paired_neural_minus_baseline")
    if gate and delta is not None and gate["paired_complete_sessions"] >= 10 and delta <= -50:
        add("neural_trailing_baseline", "warn",
            f"Neural trails the frozen baseline by ${abs(delta):.2f} after fees over "
            f"{gate['paired_complete_sessions']} paired sessions. The protocol is "
            "frozen - document the hypothesis now and act only at the review date.",
            "The neural challenger currently trails the frozen baseline on paired "
            f"after-fee results over {gate['paired_complete_sessions']} sessions; "
            "any change waits for the scheduled review.")

    if gate and gate.get("trading_days_until_review") is not None:
        remaining_days = gate["trading_days_until_review"]
        remaining_sessions = max(gate["required_sessions"] -
                                 gate["paired_complete_sessions"], 0)
        complete = gate["paired_complete_sessions"]
        fills_needed = max(gate["required_entry_fills"] - gate["entry_fills"], 0)
        fill_pace = (gate["entry_fills"] / complete) if complete else 0.0
        fills_behind = bool(fills_needed and (fill_pace <= 0 or
                            fills_needed / fill_pace > remaining_days))
        if remaining_sessions > remaining_days or fills_behind:
            add("pace_behind_review", "warn",
                f"Gate pace is behind schedule: {complete}/{gate['required_sessions']} "
                f"paired sessions and {gate['entry_fills']}/"
                f"{gate['required_entry_fills']} exact fills with roughly "
                f"{remaining_days} trading day(s) left before "
                f"{gate['review_date']}. Each incomplete-capture day is a "
                "permanently lost session, so capture uptime is the lever.")
    if gate and gate.get("incomplete_capture_sessions"):
        add("capture_incomplete_sessions", "warn",
            f"{gate['incomplete_capture_sessions']} session(s) lack complete "
            "independent quote capture and can never satisfy the promotion gate. "
            "Check the option_capture cron entry and capture readiness.")

    for row in today.get("decisions", []):
        if row.get("state") == "missed_fill":
            add("today_missed_fill", "info",
                f"Today {row.get('strategy')} signaled {row.get('direction')} but the "
                f"entry never filled ({row.get('candidate_id')}); the limit price or "
                "order age may have been too conservative for today's spread.",
                f"Strategy {row.get('strategy')} signaled today but the entry order "
                "did not fill; missed fills count as zero by protocol.")

    rates = {name: int(v.get("abstentions", 0)) / int(v["decisions"])
             for name, v in (cumulative or {}).items() if int(v.get("decisions", 0)) >= 10}
    if len(rates) >= 2 and max(rates.values()) - min(rates.values()) >= 0.25:
        high = max(rates, key=rates.get)
        low = min(rates, key=rates.get)
        add("abstention_divergence", "info",
            f"Abstention rates diverge: {high} {rates[high]:.0%} vs {low} "
            f"{rates[low]:.0%}. Paired comparisons then rest on few shared trades; "
            "note it for the review rather than tuning mid-protocol.")

    if cumulative is not None and not today.get("had_signal") and paper.get("healthy"):
        add("no_signal_day", "info",
            "No strategy decisions were recorded today (no qualifying breakout, "
            "or a market holiday). No action needed.")

    found.sort(key=lambda rec: SEVERITY_RANK.get(rec["severity"], 9))
    return found[:10]


def sanitize_digest(digest):
    cumulative = []
    for name, values in sorted((digest.get("cumulative") or {}).items()):
        unresolved = int(values.get("unresolved", 0))
        cumulative.append({
            "name": str(name)[:64],
            "decisions": int(values.get("decisions", 0)),
            "trades": int(values.get("trades", 0)),
            "abstentions": int(values.get("abstentions", 0)),
            "missed_fills": int(values.get("missed_fills", 0)),
            "exact_after_fee_outcomes": int(values.get("exact_after_fee_outcomes", 0)),
            "unresolved": unresolved,
            "pnl_state": "complete" if (values.get("complete_after_fee_pnl") is not None
                                        and unresolved == 0) else "blocked",
        })
    gate = digest.get("gate")
    public_gate = None
    if gate:
        public_gate = {key: gate.get(key) for key in (
            "paired_complete_sessions", "required_sessions", "entry_fills",
            "required_entry_fills", "candidate_sessions",
            "incomplete_capture_sessions", "review_date", "days_until_review",
            "promotion")}
    paper = digest.get("health", {}).get("paper") or {}
    capture = digest.get("health", {}).get("capture") or {}
    public = {
        "schema": "dt-daily-public-v1",
        "date": digest["date"],
        "generated_at_utc": digest["generated_at_utc"],
        "today": {"had_signal": bool(digest.get("today", {}).get("had_signal")),
                  "decisions": [{"strategy": str(row.get("strategy"))[:64],
                                 "action": row.get("action"),
                                 "direction": row.get("direction"),
                                 "state": row.get("state")}
                                for row in digest.get("today", {}).get("decisions", [])]},
        "cumulative": cumulative,
        "gate": public_gate,
        "health": {"paper_ok": bool(paper.get("healthy")),
                   "paper_last_state": str(paper.get("last_state"))[:64],
                   "capture_ok": bool(capture.get("healthy")),
                   "capture_last_state": str(capture.get("last_state"))[:64]},
        "recommendations": [{"severity": rec["severity"],
                             "text": str(rec["public_text"])[:300]}
                            for rec in digest.get("recommendations", [])[:6]],
        "note": "Counts and evidence states only; monetary paper outcomes, "
                "orders and contracts stay private.",
    }
    serialized = json.dumps(public, sort_keys=True)
    if PRIVATE_MARKERS.search(serialized):
        raise ValueError("public daily report would leak private fields")
    return public


def _money(value):
    if value is None:
        return "unresolved"
    return ("-" if value < 0 else "+") + f"${abs(float(value)):.2f}"


def format_telegram(digest):
    paper = digest.get("health", {}).get("paper") or {}
    capture = digest.get("health", {}).get("capture") or {}
    lines = [f"DT paper daily report - {digest['date']}",
             "Health: paper " + ("ok" if paper.get("healthy") else "UNHEALTHY") +
             f" ({paper.get('last_state')}) | capture " +
             ("ok" if capture.get("healthy") else "UNHEALTHY") +
             f" ({capture.get('last_state')})", ""]
    lines.append("Today:")
    today = digest.get("today", {}).get("decisions", [])
    if today:
        for row in today:
            lines.append(f"  {row.get('strategy')}: {row.get('action')} "
                         f"{row.get('direction')} -> {row.get('state')} "
                         f"{_money(row.get('pnl_after_fees'))}")
    else:
        lines.append("  no strategy decisions recorded")
    lines.append("")
    lines.append("Cumulative after-fee P&L:")
    cumulative = digest.get("cumulative")
    if cumulative:
        for name, values in sorted(cumulative.items()):
            flag = "*" if values.get("unresolved") else ""
            lines.append(
                f"  {name}: {_money(values.get('resolved_after_fee_pnl'))}{flag} "
                f"({values.get('decisions')} dec / {values.get('trades')} trades / "
                f"{values.get('missed_fills')} missed / "
                f"{values.get('unresolved')} unresolved)")
        if any(values.get("unresolved") for values in cumulative.values()):
            lines.append("  * unresolved items block the complete-P&L claim")
    elif cumulative is not None:
        lines.append("  no strategy activity recorded yet")
    else:
        lines.append("  strategy report unavailable")
    gate = digest.get("gate")
    lines.append("")
    if gate:
        lines.append(f"Gate: {gate['paired_complete_sessions']}/"
                     f"{gate['required_sessions']} paired sessions | "
                     f"{gate['entry_fills']}/{gate['required_entry_fills']} exact "
                     f"fills | review {gate['review_date']} "
                     f"(~{gate['trading_days_until_review']} trading days)")
        totals = gate.get("totals_after_order_fees") or {}
        lines.append("Paired delta (neural - baseline): "
                     f"{_money(totals.get('paired_neural_minus_baseline'))} | "
                     f"promotion: {gate.get('promotion')}")
    else:
        lines.append("Gate: paired report unavailable")
    recs = digest.get("recommendations", [])
    lines.append("")
    lines.append("Recommendations:")
    if recs:
        for index, rec in enumerate(recs, 1):
            lines.append(f"{index}. [{rec['severity']}] {rec['text']}")
    else:
        lines.append("none - all checks clear")
    lines.append("")
    lines.extend(digest.get("notes", []))
    return "\n".join(lines)


def split_message(text, limit=TELEGRAM_LIMIT):
    chunks, current = [], ""
    for line in text.split("\n"):
        while len(line) > limit:  # defensive: single over-long line
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = line if not current else current + "\n" + line
        if len(candidate) <= limit:
            current = candidate
        else:
            chunks.append(current)
            current = line
    if current:
        chunks.append(current)
    return chunks


def send_telegram(token, chat_id, text, *, opener=None):
    opener = opener or urllib.request.urlopen
    chunks = split_message(text)
    for chunk in chunks:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=json.dumps({"chat_id": chat_id, "text": chunk}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with opener(request, timeout=8) as response:
            if response.status >= 300:
                raise RuntimeError(f"telegram HTTP {response.status}")
    return len(chunks)


def write_outputs(public, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (public["date"] + ".json")
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(public, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(target)
    dates = sorted((p.stem for p in out_dir.iterdir() if DATE_FILE.match(p.name)),
                   reverse=True)
    index = {"schema": "dt-daily-index-v1", "latest": dates[0] if dates else None,
             "dates": dates}
    temp = out_dir / "index.tmp"
    temp.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    temp.replace(out_dir / "index.json")
    return {"report": str(target), "index": str(out_dir / "index.json")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/forward_evidence.sqlite")
    parser.add_argument("--capture-db", type=Path,
                        default=ROOT / "data/option_evidence.sqlite")
    parser.add_argument("--paired", type=Path,
                        default=ROOT / "results/paired_paper_report.json")
    parser.add_argument("--strategies", type=Path,
                        default=ROOT / "results/strategy_paper_report.json")
    parser.add_argument("--date", default=None,
                        help="report date (ET), default today")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "results/daily")
    parser.add_argument("--send", action="store_true",
                        help="deliver the private digest to Telegram")
    args = parser.parse_args(argv)
    load_paper_env()
    now = datetime.now(timezone.utc)
    report_date = args.date or datetime.now(ET_ZONE).date().isoformat()
    paper_health = status(args.db, now=now, max_age=HEARTBEAT_MAX_AGE, prefix="paper")
    capture_health = status(args.capture_db, now=now, max_age=HEARTBEAT_MAX_AGE,
                            prefix="capture")
    digest = build_digest(report_date, _read(args.strategies), _read(args.paired),
                          paper_health, capture_health, now=now)
    digest["recommendations"] = recommendations(digest)
    outputs = write_outputs(sanitize_digest(digest), args.out_dir)
    sent_chunks = 0
    if args.send:
        token = os.getenv("TELEGRAM_BOT_TOKEN")
        chat_id = os.getenv("TELEGRAM_CHAT_ID")
        if not token or not chat_id:
            raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required "
                             "with --send")
        sent_chunks = send_telegram(token, chat_id, format_telegram(digest))
    print(json.dumps({"date": report_date,
                      "recommendations": [rec["id"] for rec in digest["recommendations"]],
                      "public_report": outputs["report"],
                      "sent_chunks": sent_chunks}))


if __name__ == "__main__":
    main()
