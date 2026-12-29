"""Slow VRP historical replay - scores studies/SLOW_VRP_HISTORICAL_SPEC.md.

Frozen rules only; registered at studies/index.json id slow-vrp-historical-v1
(protocol sha256 3d5e823bfe2564bf5619bf1650304b3f8b51e68f58aecef886ad4be57c829aee)
before any mark file was opened. This runner verifies the evidence digests
fail-closed, replays each selected cycle against its daily 15:45 ET marks,
and writes the scored report.

Pure replay logic lives in functions with no databento dependency so the
offline tests exercise exit priority, fees, settlement, overlap skip,
missing marks, reserve accounting, the verdict bar and the bootstrap
without the evidence files.

Usage:
  python slow_vrp_replay.py <evidence-dir> <report-out.json>
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

MANIFEST_SHA = "eab2613d0ec882f9def60336df2b2244dc9f91b1d1dd011019706eb1b864cf24"
SPY_SHA = "8e35f8bf6a40ca3dc8413d2d41b3860b6d7e689ad06a1f699430e3ee1d3ef89a"
BOOT_DRAWS, BOOT_SEED, BONFERRONI_M = 20000, 1545, 32
QUOTE_FEES, SETTLE_FEES = 4.0, 2.0


# ---------------------------------------------------------------- pure logic

def valid_leg(q, needed_side):
    """Spec: bid > 0, not crossed, positive size on the needed side."""
    return (q is not None and q["bid"] > 0 and q["bid"] <= q["ask"]
            and q[f"{needed_side}_sz"] > 0)


def resolve_cycle(credit, entry, expiry, k_short, k_long, day_marks,
                  settle_close, last_mark_session):
    """Replay one cycle against its ordered daily marks.

    day_marks: sorted [(session_date, short_quote|None, long_quote|None)]
    for sessions strictly after entry. Quotes are dicts with
    bid/ask/bid_sz/ask_sz. settle_close: SPY raw close on expiry (or None).
    Returns a result dict; status is completed or unresolved.
    """
    missing = 0
    for day, sq, lq in day_marks:
        if day <= entry or day > expiry:
            continue
        if not (valid_leg(sq, "ask") and valid_leg(lq, "bid")):
            missing += 1
            continue
        d = sq["ask"] - lq["bid"]  # buy back short at ask, sell long at bid
        dte = (expiry - day).days
        if d <= credit / 2:
            reason = "profit"
        elif d >= 2 * credit:
            reason = "loss"
        elif dte <= 21:
            reason = "time"
        else:
            continue
        return dict(status="completed", exit_date=day, exit_reason=reason,
                    debit=round(d, 4), fees=QUOTE_FEES,
                    net=round((credit - d) * 100 - QUOTE_FEES, 2),
                    hold_days=(day - entry).days, missing_marks=missing)
    if expiry > last_mark_session:
        return dict(status="unresolved", missing_marks=missing,
                    note="expiry after last available mark session")
    if settle_close is None:
        raise SystemExit(f"no SPY close for expiry {expiry}; cannot settle")
    d = max(k_short - settle_close, 0.0) - max(k_long - settle_close, 0.0)
    return dict(status="completed", exit_date=expiry, exit_reason="expiry",
                debit=round(d, 4), fees=SETTLE_FEES,
                net=round((credit - d) * 100 - SETTLE_FEES, 2),
                hold_days=(expiry - entry).days, missing_marks=missing,
                settle_close=settle_close)


def replay(cycles, marks_by_cycle, spy_close, last_mark_session):
    """Walk candidates in entry order, enforcing one spread at a time.

    cycles: [(entry, expiry, credit, k_short, k_long, extra_dict)]
    marks_by_cycle: entry_date -> day_marks list (see resolve_cycle).
    spy_close: date -> raw close. Returns list of per-cycle records.
    """
    out = []
    open_until = None  # exit session of the previous open cycle
    for entry, expiry, credit, k_short, k_long, extra in cycles:
        rec = dict(entry=entry.isoformat(), expiry=expiry.isoformat(),
                   credit=credit, k_short=k_short, k_long=k_long, **extra)
        if open_until is not None and entry <= open_until:
            rec.update(status="skipped_overlap",
                       note=f"previous cycle open through {open_until}")
            out.append(rec)
            continue
        if credit <= 0:
            rec.update(status="skipped_credit")
            out.append(rec)
            continue
        res = resolve_cycle(credit, entry, expiry, k_short, k_long,
                            marks_by_cycle[entry],
                            spy_close.get(expiry), last_mark_session)
        rec.update(res)
        if res["status"] == "completed":
            open_until = res["exit_date"]
            rec["exit_date"] = res["exit_date"].isoformat()
            rec["reserve"] = round((5 - credit) * 100 + 4, 2)
            rec["reserve_breach"] = -rec["net"] > rec["reserve"]
            s0 = spy_close.get(entry)
            lo = min((c for d, c in spy_close.items()
                      if entry < d <= res["exit_date"]), default=None)
            rec["crash_in_hold"] = bool(s0 and lo is not None and lo <= 0.9 * s0)
        else:
            open_until = date.max  # unresolved stays open
        out.append(rec)
    return out


def score(records):
    """Apply the frozen verdict bar to completed cycles."""
    done = [r for r in records if r["status"] == "completed"]
    nets = [r["net"] for r in done]
    agg = dict(candidates=len(records), completed=len(done),
               unresolved=sum(r["status"] == "unresolved" for r in records),
               skipped=sum(r["status"].startswith("skipped") for r in records),
               total_net=round(sum(nets), 2),
               wins=sum(n > 0 for n in nets),
               missing_mark_days=sum(r.get("missing_marks", 0) for r in records))
    if len(done) < 24:
        agg["verdict"] = "UNDERPOWERED"
        return agg
    gross_w = sum(n for n in nets if n > 0)
    gross_l = sum(n for n in nets if n < 0)
    pf = gross_w / abs(gross_l) if gross_l else float("inf")
    cum = peak = max_dd = 0.0
    for n in nets:
        cum += n
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    mean_reserve = sum(r["reserve"] for r in done) / len(done)
    breach = any(r["reserve_breach"] for r in done)
    agg.update(profit_factor=round(pf, 3), max_drawdown=round(max_dd, 2),
               mean_reserve=round(mean_reserve, 2), reserve_breach=breach,
               crash_exposure=("tested" if any(r.get("crash_in_hold")
                                               for r in done) else "untested"))
    ok = (agg["total_net"] > 0 and pf > 1.2 and not breach
          and max_dd <= 3 * mean_reserve)
    agg["verdict"] = "INDICATIVE_POSITIVE" if ok else "NOT_SUPPORTED"
    return agg


def bootstrap(nets, draws=BOOT_DRAWS, seed=BOOT_SEED, m=BONFERRONI_M):
    """IID bootstrap: centered one-sided add-one p for mean > 0, 95% CI."""
    rng = random.Random(seed)
    n = len(nets)
    obs = sum(nets) / n
    means = sorted(sum(rng.choice(nets) for _ in range(n)) / n
                   for _ in range(draws))
    exceed = sum(1 for mb in means if mb - obs >= obs)  # null: centered at 0
    p = (exceed + 1) / (draws + 1)
    return dict(mean=round(obs, 2), draws=draws, seed=seed,
                p_one_sided=round(p, 5),
                p_bonferroni=round(min(1.0, m * p), 5), family_m=m,
                ci95=[round(means[int(0.025 * draws)], 2),
                      round(means[int(0.975 * draws) - 1], 2)])


# ------------------------------------------------------------ evidence I/O

def edt(day):
    """US daylight saving: 2nd Sunday of March through 1st Sunday of November."""
    mar = date(day.year, 3, 8)
    start = mar + timedelta((6 - mar.weekday()) % 7)
    nov = date(day.year, 11, 1)
    end = nov + timedelta((6 - nov.weekday()) % 7)
    return start <= day < end


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_marks(path, short_sym, long_sym):
    """Last cbbo-1m record per leg in 15:30:00-15:45:59 ET, per session."""
    import databento as db
    df = db.DBNStore.from_file(path).to_df()
    days = {}
    for ts, row in df.iterrows():
        d = ts.date()
        off = 4 if edt(d) else 5
        et = (ts - timedelta(hours=off)).time()
        et_day = (ts - timedelta(hours=off)).date()
        if not (time(15, 30) <= et <= time(15, 45, 59)):
            continue
        q = dict(bid=float(row["bid_px_00"]), ask=float(row["ask_px_00"]),
                 bid_sz=int(row["bid_sz_00"]), ask_sz=int(row["ask_sz_00"]))
        slot = days.setdefault(et_day, {})
        if row["symbol"] == short_sym:
            slot["short"] = q  # rows are time-ordered; keep the last
        elif row["symbol"] == long_sym:
            slot["long"] = q
    # every session with any record for either leg counts as a session
    all_days = sorted({(ts - timedelta(hours=4 if edt(ts.date()) else 5)).date()
                       for ts in df.index})
    return [(d, days.get(d, {}).get("short"), days.get(d, {}).get("long"))
            for d in all_days]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    evidence, report_out = Path(sys.argv[1]), Path(sys.argv[2])

    manifest_path = evidence / "phaseA_selection.json"
    spy_path = evidence / "spy_daily.csv"
    if sha256(manifest_path) != MANIFEST_SHA:
        raise SystemExit("phaseA_selection.json digest mismatch; refusing to score")
    if sha256(spy_path) != SPY_SHA:
        raise SystemExit("spy_daily.csv digest mismatch; refusing to score")
    sel = json.loads(manifest_path.read_text())
    for name, want in sel["sha256"].items():
        got = sha256(evidence / name)
        if got != want:
            raise SystemExit(f"{name} digest mismatch; refusing to score")

    spy_close = {date.fromisoformat(r["date"]): float(r["close"])
                 for r in csv.DictReader(spy_path.open(newline=""))}

    cycles, marks_by_cycle = [], {}
    last_mark = date.min
    for c in sel["cycles"]:
        if not c.get("legs"):
            continue
        entry = date.fromisoformat(c["entry"])
        expiry = date.fromisoformat(c["expiry"])
        legs = c["legs"]
        cycles.append((entry, expiry, legs["credit"],
                       legs["short"]["strike"], legs["long"]["strike"],
                       dict(entry_iv=legs["short"]["iv"],
                            short_delta=legs["short"]["delta"])))
        dm = load_marks(evidence / f"marks_{c['entry']}.dbn.zst",
                        legs["short"]["symbol"], legs["long"]["symbol"])
        marks_by_cycle[entry] = dm
        if dm:
            last_mark = max(last_mark, dm[-1][0])
        print(f"{entry}: {len(dm)} mark sessions loaded")

    records = replay(cycles, marks_by_cycle, spy_close, last_mark)
    agg = score(records)
    nets = [r["net"] for r in records if r["status"] == "completed"]
    boot = bootstrap(nets) if nets else None

    report = dict(study="slow-vrp-historical-v1",
                  spec="studies/SLOW_VRP_HISTORICAL_SPEC.md",
                  last_mark_session=last_mark.isoformat(),
                  aggregate=agg, bootstrap_secondary=boot, cycles=records)
    report_out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(agg, indent=2))
    if boot:
        print("bootstrap (secondary):", json.dumps(boot))
    print(f"report written to {report_out}")


if __name__ == "__main__":
    main()
