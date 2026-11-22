"""Render an offline SVG map of the 11 components and actual evidence state."""
from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

from forward_capture import COMPONENTS, Ledger

ROOT = Path(__file__).resolve().parent
POS = {
    "scanner": (72, 230), "news": (72, 350), "analyst": (72, 470),
    "pelosi": (72, 590), "entry": (540, 210), "exit": (540, 325),
    "timemachine": (540, 440), "budget": (540, 555), "risk": (540, 670),
    "broker": (1090, 325), "alerts": (1090, 515),
}
LABELS = {"scanner": "Chart Scanner", "news": "News Monitor",
          "analyst": "Earnings Analyst", "pelosi": "Pelosi Tracker",
          "entry": "Entry Timer", "exit": "Exit Planner",
          "timemachine": "Time Machine", "budget": "Budget Manager",
          "risk": "Risk Manager", "broker": "Paper Broker",
          "alerts": "Price Alerts"}
DESCRIPTIONS = {
    "scanner": "completed bars and setup", "news": "headline first seen",
    "analyst": "earnings facts as known", "pelosi": "public filing lag",
    "entry": "signal then next open", "exit": "stop / target / flat",
    "timemachine": "10k simulated paths", "budget": "$50 planned loss cap",
    "risk": "allow / block + reason", "broker": "exact order + fills + fees",
    "alerts": "touch != delivery or fill",
}


def edge(src, dst, *, active=False, bend=0):
    x1, y1 = POS[src]
    x2, y2 = POS[dst]
    left, right = x1 + 310, x2
    cy1, cy2 = y1 + 35, y2 + 35
    if src in ("entry", "exit", "timemachine", "budget", "risk") and dst in POS:
        left, right = x1 + 310, x2
    mid = (left + right) / 2 + bend
    d = f"M{left},{cy1} C{mid},{cy1} {mid},{cy2} {right},{cy2}"
    return (f'<path d="{d}" class="{"active" if active else "dormant"}" '
            f'marker-end="url(#{"arrow-hot" if active else "arrow-dim"})"/>')


def node(key, count, *, modelled=False):
    x, y = POS[key]
    accent = "#34e2d5" if count else ("#ac8dff" if modelled else "#60708b")
    state = f"{count} FORWARD EVENTS" if count else ("MODELLED IN SPY REPLAY" if modelled else "AWAITING EVIDENCE")
    title = escape(f"{LABELS[key]}: {state}. {DESCRIPTIONS[key]}.")
    return f'''<g class="node">
      <title>{title}</title>
      <rect x="{x}" y="{y}" width="310" height="74" rx="17" class="node-bg"/>
      <rect x="{x}" y="{y+9}" width="4" height="56" rx="2" fill="{accent}"/>
      <text x="{x+22}" y="{y+29}" class="node-title">{escape(LABELS[key])}</text>
      <text x="{x+22}" y="{y+54}" class="node-sub">{escape(DESCRIPTIONS[key])}</text>
      <circle cx="{x+277}" cy="{y+25}" r="6" fill="{accent}"/>
      <text x="{x+305}" y="{y+67}" class="node-count" text-anchor="end">{escape(state)}</text>
    </g>'''


def decision_card(trade, x, y, label):
    pnl = trade["pnl"]["5"]
    color = "#48e3bf" if pnl >= 0 else "#ff6f91"
    sign = "+" if pnl >= 0 else "−"
    amount = f"{abs(pnl):.2f}"
    return f'''<g>
      <rect x="{x}" y="{y}" width="445" height="170" rx="20" class="decision-bg"/>
      <text x="{x+24}" y="{y+29}" class="card-kicker">{escape(label)}  /  {trade["date"]}</text>
      <text x="{x+24}" y="{y+63}" class="card-title">SPY  /  {trade["shares"]} shares</text>
      <text x="{x+24}" y="{y+90}" class="card-detail">{trade["entry_at_et"]} entry  →  {trade["exit_at_et"]} {trade["outcome"]}</text>
      <text x="{x+24}" y="{y+118}" class="card-detail">Entry ${trade["entry"]:.2f}  ·  Stop ${trade["stop"]:.2f}</text>
      <text x="{x+24}" y="{y+148}" class="card-detail">MODELLED 5 bps/side + $2</text>
      <text x="{x+417}" y="{y+144}" text-anchor="end" class="card-pnl" fill="{color}">{sign}${amount}</text>
    </g>'''


def render(trades, forward_counts, holdout_summary):
    holdout = [t for t in trades if t["cohort"] == "holdout"]
    cases = [max(holdout, key=lambda t: t["pnl"]["5"]),
             min(holdout, key=lambda t: t["pnl"]["5"]),
             next((t for t in holdout if t["outcome"] == "flat"), holdout[0])]
    edges = [edge("scanner", "entry", active=True),
             edge("news", "entry", bend=-80), edge("analyst", "risk", bend=-20),
             edge("pelosi", "risk", bend=60), edge("entry", "exit", active=True, bend=235),
             edge("exit", "timemachine", bend=240),
             edge("timemachine", "budget", bend=250),
             edge("budget", "risk", active=True, bend=250),
             edge("risk", "broker", bend=40), edge("broker", "alerts", bend=110)]
    nodes = [node(k, forward_counts.get(k, 0), modelled=k in
                  {"scanner", "entry", "exit", "budget", "risk"}) for k in COMPONENTS]
    cards = [decision_card(t, 62 + i * 490, 875, name) for i, (t, name) in enumerate(
        zip(cases, ("BEST HOLDOUT", "WORST HOLDOUT", "TIME EXIT")))]
    n = holdout_summary["trades"]
    gross = holdout_summary["by_cost_bps_per_side"]["0"]["net_pnl"]
    net = holdout_summary["by_cost_bps_per_side"]["5"]["net_pnl"]
    gross_text = f"{'+' if gross >= 0 else '−'}${abs(gross):.2f}"
    net_text = f"{'+' if net >= 0 else '−'}${abs(net):.2f}"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1530 1120" role="img" aria-label="Eleven-part trading decision map with three retrospective SPY examples">
<defs>
  <linearGradient id="bg" x2="1" y2="1"><stop stop-color="#091326"/><stop offset=".55" stop-color="#0c1735"/><stop offset="1" stop-color="#11102c"/></linearGradient>
  <radialGradient id="glow"><stop stop-color="#244c8d" stop-opacity=".5"/><stop offset="1" stop-color="#244c8d" stop-opacity="0"/></radialGradient>
  <pattern id="grid" width="42" height="42" patternUnits="userSpaceOnUse"><path d="M42 0H0V42" fill="none" stroke="#5a6995" stroke-opacity=".12"/></pattern>
  <marker id="arrow-hot" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#38daca"/></marker>
  <marker id="arrow-dim" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#617097"/></marker>
  <style>
    text {{font-family:Inter,ui-sans-serif,system-ui,Arial,sans-serif}}
    .title {{font-size:39px;font-weight:800;fill:#f2f7ff;letter-spacing:.5px}}
    .subtitle {{font-size:17px;fill:#a7b7d3}} .label {{font-size:13px;fill:#84a6d0;letter-spacing:2.3px;font-weight:700}}
    .node-bg {{fill:#172441;stroke:#506582;stroke-opacity:.55;stroke-width:1.3}}
    .node-title {{fill:#f1f6ff;font-size:19px;font-weight:700}}
    .node-sub {{fill:#a5b5d0;font-size:13px}} .node-count {{fill:#7189aa;font-size:9px;letter-spacing:1px}}
    .dormant {{fill:none;stroke:#7080a6;stroke-width:2;stroke-dasharray:6 7;opacity:.5}}
    .active {{fill:none;stroke:#34e0d0;stroke-width:3.5;opacity:.9}}
    .decision-bg {{fill:#182540;stroke:#526a91;stroke-width:1.2}}
    .card-kicker {{fill:#8dabc8;letter-spacing:1.5px;font-size:12px;font-weight:700}}
    .card-title {{fill:#fff;font-size:22px;font-weight:750}} .card-detail {{fill:#bdcbe0;font-size:13px}}
    .card-pnl {{font-size:22px;font-weight:800}}
  </style>
</defs>
<rect width="1530" height="1120" fill="url(#bg)"/>
<rect width="1530" height="1120" fill="url(#grid)"/>
<circle cx="685" cy="350" r="540" fill="url(#glow)"/>
<text x="62" y="66" class="label">DAY TRADER 11 LAB  /  EVIDENCE FLOW</text>
<text x="62" y="116" class="title">The Decision Constellation</text>
<text x="62" y="148" class="subtitle">11 components · 3 decision states · 1 cost-sensitive SPY experiment</text>
<rect x="1170" y="62" width="292" height="55" rx="15" fill="#213253" stroke="#487b92"/>
<text x="1190" y="86" fill="#37ddcb" font-size="12" font-weight="800">READ ONLY  ·  PAPER RESEARCH</text>
<text x="1190" y="105" fill="#afc2dd" font-size="11">No live order or alert delivery</text>
<text x="72" y="204" class="label">01  /  OBSERVE</text>
<text x="540" y="185" class="label">02  /  DECIDE</text>
<text x="1090" y="300" class="label">03  /  EXECUTE &amp; MONITOR</text>
<g>{''.join(edges)}</g>
<g>{''.join(nodes)}</g>
<line x1="62" y1="796" x2="1464" y2="796" stroke="#6886ae" opacity=".38"/>
<text x="62" y="829" class="label">THREE REAL DATES  /  RETROSPECTIVE MODELS, NOT BROKER FILLS</text>
<text x="62" y="854" class="subtitle">An observed signal can be profitable before costs and lose after execution.</text>
{''.join(cards)}
<circle cx="80" cy="1081" r="6" fill="#34e2d5"/><text x="95" y="1086" fill="#b8cce3" font-size="13">Forward event captured</text>
<circle cx="327" cy="1081" r="6" fill="#ac8dff"/><text x="342" y="1086" fill="#b8cce3" font-size="13">Historical model only</text>
<circle cx="580" cy="1081" r="6" fill="#60708b"/><text x="595" y="1086" fill="#b8cce3" font-size="13">Evidence missing</text>
<text x="1464" y="1086" text-anchor="end" fill="#9cabc7" font-size="13">Holdout: {n} trades · {gross_text} no cost · {net_text} assumed net</text>
</svg>'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trades", type=Path, default=ROOT / "results/spy_orb.json")
    ap.add_argument("--db", type=Path, default=ROOT / "data/forward_evidence.sqlite")
    ap.add_argument("--out", type=Path, default=ROOT / "results/decision_map.svg")
    args = ap.parse_args()
    report = json.loads(args.trades.read_text(encoding="utf-8"))
    counts = {}
    if args.db.exists():
        ledger = Ledger(args.db)
        try:
            counts = {c: sum(1 for _ in ledger.rows(component=c)) for c in COMPONENTS}
        finally:
            ledger.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(report["trades"], counts,
                               report["summaries"]["holdout"]), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
