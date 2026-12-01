"""Acquire the study basket on the host holding Alpaca market-data credentials."""
import argparse
import csv
from datetime import datetime, timezone
from itertools import groupby
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError

from fetch_premarket import fetch_bars
from forward_capture import load_paper_env
from spy_orb import ET
from universe_data import PROTOCOL, build_manifest

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "archives" / "sip_basket"
HEADER = ("iminu", "idte", "itick", "pcls", "phgh", "plow", "popn", "pvol")


def monthly_grid(reference):
    """Use just timestamps from the frozen regular-session calendar, including early closes."""
    with reference.open(newline="") as f:
        stamps = sorted(row["iminu"] for row in csv.DictReader(f))
    if not stamps or len(set(stamps)) != len(stamps):
        raise ValueError("empty or duplicated reference minute grid")
    return [list(group) for _, group in groupby(stamps, key=lambda stamp: stamp[:6])]


def boundary(stamp):
    return datetime.strptime(stamp, "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ")


def download_month(symbol, grid, key, secret):
    for attempt in range(5):
        try:
            return fetch_bars(key, secret, symbol=symbol, feed="sip", asof="-",
                              start=boundary(grid[0]), end=boundary(grid[-1]))
        except (HTTPError, URLError, TimeoutError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == 4:
                raise
            delay = 2 ** attempt
            if isinstance(exc, HTTPError) and exc.headers:
                retry = exc.headers.get("Retry-After", "")
                if retry.isdigit():
                    delay = max(delay, int(retry))
            time.sleep(delay)


def write_month(writer, bars, grid):
    expected = set(grid)
    seen = set()
    prior = ""
    for b in bars:
        dt = datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.second or dt.microsecond:
            raise ValueError("invalid minute-bar timestamp")
        stamp = dt.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")
        if stamp <= prior or not grid[0] <= stamp <= grid[-1]:
            raise ValueError("unordered, duplicate, or out-of-window bar")
        prior = stamp
        if stamp not in expected:
            continue
        o, h, l, c = (b[k] for k in ("o", "h", "l", "c"))
        v = b["v"]
        if not (all(math.isfinite(x) for x in (o, h, l, c, v)) and
                0 < l <= min(o, c) and max(o, c) <= h and v >= 0):
            raise ValueError(f"invalid OHLCV at {stamp}")
        # itick is the regular-session minute ordinal in the frozen vendor CSV.
        day_start = datetime.strptime(stamp[:8], "%Y%m%d").replace(
            hour=9, minute=30, tzinfo=ET)
        ordinal = int((dt - day_start).total_seconds() // 60) + 1
        writer.writerow((stamp, stamp[:8], ordinal, c, h, l, o, v))
        seen.add(stamp)
    if not seen:
        raise ValueError(f"no regular-session bars returned for {grid[0][:6]}")
    return {"reference_minutes": len(grid), "observed_minutes": len(seen),
            "missing_minutes": len(expected - seen)}


def acquire(directory, reference, symbols, key, secret):
    if directory.exists():
        raise FileExistsError(f"{directory} exists; choose a new output directory")
    if not key or not secret:
        raise ValueError("missing Alpaca credentials on this host")
    months = monthly_grid(reference)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "dataset"
        stage.mkdir(mode=0o700)
        coverage = {}
        for symbol in symbols:
            coverage[symbol] = {}
            with (stage / f"{symbol}_1min.csv").open("w", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(HEADER)
                for grid in months:
                    bars = download_month(symbol, grid, key, secret)
                    coverage[symbol][grid[0][:6]] = write_month(writer, bars, grid)
            print(f"{symbol}: downloaded and validated", flush=True)
        source = {"source": "Alpaca historical stock bars API v2, feed=sip, timeframe=1Min, asof=-",
                  "adjustment": "raw (as-traded price and volume)"}
        manifest = build_manifest(stage, dict.fromkeys(symbols, source))
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (stage / "coverage.json").write_text(json.dumps(coverage, indent=2) + "\n")
        stage.rename(directory)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    load_paper_env(args.env_file)
    protocol = json.loads((ROOT / PROTOCOL).read_text())
    symbols = list(dict.fromkeys(["SPY", *protocol["requested_symbols"]]))
    result = acquire(args.out, ROOT / "data" / "spy_1min.csv", symbols,
                     os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID"),
                     os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY"))
    print(json.dumps({s: r["row_count"] for s, r in result["symbols"].items()}))
