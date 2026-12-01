"""Compare preselected SPY opening/closing half-hours to an independent reference."""
import argparse
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path

from spy_orb import ET, read_days

REFERENCE = ("https://huggingface.co/datasets/syncster-data/historical-market-data/resolve/"
             "eff0dac55d843b3b83caec819efa213021a3e3e5/data/stocks/1m/S/SPY.parquet")
FIELDS = ("open", "high", "low", "close")
WINDOWS = {"opening": time(9, 30), "closing": time(15, 30)}


def sample_dates(days):
    """Eight evenly spaced complete sessions per calendar year, including endpoints."""
    sample = []
    for year in ("2024", "2025", "2026"):
        dates = sorted(d for d in days if d[:4] == year)
        if len(dates) < 8:
            raise ValueError(f"insufficient primary sessions in {year}")
        sample.extend(dates[round(i * (len(dates) - 1) / 7)] for i in range(8))
    return sample


def reference_windows(sample, parquet=REFERENCE, *, sip_csv=None):
    # Optional verification-only dependency. A pinned remote parquet or local
    # independent export with the same UTC ts, symbol and OHLC schema works.
    import duckdb
    conn = duckdb.connect()
    try:
        conn.execute("SET TimeZone='UTC'")
        conn.execute("CREATE TABLE windows(day VARCHAR, name VARCHAR, start_at TIMESTAMPTZ, end_at TIMESTAMPTZ)")
        for day in sample:
            for name, local in WINDOWS.items():
                start = datetime.combine(datetime.fromisoformat(day).date(), local, ET).astimezone(timezone.utc)
                conn.execute("INSERT INTO windows VALUES (?, ?, ?, ?)", [day, name, start, start + timedelta(minutes=30)])
        source = "SELECT ts, open, high, low, close FROM read_parquet(?) WHERE symbol='SPY'"
        if sip_csv is not None:
            # The downloader retains UTC minute-start strings and raw as-traded prices.
            source = """SELECT
                    strptime(iminu, '%Y%m%d%H%M%S')::TIMESTAMPTZ AS ts,
                    popn::DOUBLE AS open, phgh::DOUBLE AS high,
                    plow::DOUBLE AS low, pcls::DOUBLE AS close
                FROM read_csv(?, all_varchar=true)
            """
        rows = conn.execute(f"""
            SELECT day, name, count(b.ts), count(DISTINCT b.ts),
                   count(*) FILTER (WHERE isfinite(b.open) AND isfinite(b.close)
                        AND isfinite(b.low) AND isfinite(b.high) AND b.low > 0
                        AND b.low <= least(b.open,b.close) AND b.high >= greatest(b.open,b.close)
                        AND date_trunc('minute', b.ts) = b.ts),
                   arg_min(b.open,b.ts), max(b.high), min(b.low), arg_max(b.close,b.ts)
            FROM windows w LEFT JOIN ({source}) b
              ON b.ts >= w.start_at AND b.ts < w.end_at
            GROUP BY day, name ORDER BY day,name
        """, [str(sip_csv) if sip_csv is not None else parquet]).fetchall()
    finally:
        conn.close()
    return {(d, w): {"rows": n, "unique_minutes": unique, "valid_rows": valid,
                     "ohlc": values if n == unique == valid == 30 else None}
            for d, w, n, unique, valid, *values in rows}


def compare(days, selected, reference):
    rows = {}
    for day in selected:
        windows = rows[day] = {}
        for name, bars in (("opening", days[day][:30]), ("closing", days[day][-30:])):
            local = [bars[0][0], max(b[1] for b in bars), min(b[2] for b in bars), bars[-1][3]]
            ref = reference[day, name]
            diffs = None
            if ref["ohlc"] is not None:
                diffs = dict(zip(FIELDS, (round(a-b, 6) for a,b in zip(local, ref["ohlc"]))))
            windows[name] = {"reference_minutes": ref["unique_minutes"], "reference_rows": ref["rows"],
                             "difference_usd_primary_minus_reference": diffs}
    complete = sum(all(w["difference_usd_primary_minus_reference"] is not None for w in ws.values())
                   for ws in rows.values())
    diffs = [abs(v) for ws in rows.values() for w in ws.values()
             for v in (w["difference_usd_primary_minus_reference"] or {}).values()]
    return {"selected_sessions": len(selected), "fully_compared_sessions": complete,
            "comparable_field_values": len(diffs), "exact_matches": diffs.count(0),
            "within_one_cent": sum(v <= .01 for v in diffs),
            "maximum_absolute_difference_usd": max(diffs, default=None), "sessions": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", type=Path, default=Path("data/spy_1min.csv"))
    refs = ap.add_mutually_exclusive_group()
    refs.add_argument("--reference-parquet", default=REFERENCE)
    refs.add_argument("--reference-sip-csv", type=Path, help="SPY_1min.csv from the raw Alpaca SIP basket")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    days, _ = read_days(args.csv)
    dates = sample_dates(days)
    sip = args.reference_sip_csv
    result = compare(days, dates, reference_windows(dates, args.reference_parquet, sip_csv=sip))
    result.update(primary_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest(),
                  reference="Alpaca SIP raw SPY minute bars" if sip else args.reference_parquet,
                  selection="Eight evenly spaced complete primary sessions per year, fixed before comparing.",
                  windows_et="09:30–09:59 and 15:30–15:59 inclusive, UTC bar starts.",
                  adjustment=("SIP reference uses raw as-traded prices. The original CSV's feed and "
                              "adjustment policy are undocumented. Price differences alone cannot "
                              "identify a corporate action." if sip else
                              "Reference adjustment policy and upstream vendor independence are undocumented. Price differences alone cannot identify a corporate action."))
    if sip:
        result["reference_sha256"] = hashlib.sha256(sip.read_bytes()).hexdigest()
    name = "spy_sip_source_check.json" if sip else "spy_source_check.json"
    out = args.out or Path("results/research") / name
    out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k:v for k,v in result.items() if k != "sessions"}, indent=2))


if __name__ == "__main__":
    main()
