"""Offline reproducible checks for the separate eleven-part research lab."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from spy_orb import run
from render_decision_map import render
from forward_capture import COMPONENTS, Ledger

ROOT = Path(__file__).resolve().parent
UPSTREAM_COMMIT = "3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd"


def check_suite(cwd: Path, test_dir: str):
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", test_dir, "-q"]
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(f"Suite failed in {cwd}:\n{output}")
    match = re.search(r"Ran (\d+) tests?", output)
    if not match:
        raise RuntimeError(f"Test count unavailable: {output}")
    return int(match.group(1))


def main():
    vendor_tests = check_suite(ROOT / "vendor", "tests")
    lab_tests = check_suite(ROOT, "tests")
    result = run(ROOT / "data" / "spy_1min.csv")
    result["input"] = "data/spy_1min.csv"
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / "spy_orb.json").write_text(json.dumps(result, indent=2) + "\n")
    summary = {"upstream_repo": "Jakeschincariol/day-trader-skill",
               "upstream_commit": UPSTREAM_COMMIT,
               "upstream_offline_tests_passed": vendor_tests,
               "lab_tests_passed": lab_tests,
               "spy_data_sha256": result["input_sha256"],
               "spy_summaries": result["summaries"],
               "boundary": "Price-only SPY test; no option fills, live broker orders or news/disclosure backtest"}
    (out / "validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    db_path = ROOT / "data/forward_evidence.sqlite"
    counts = {}
    if db_path.exists():
        ledger = Ledger(db_path)
        try:
            counts = {c: sum(1 for _ in ledger.rows(component=c)) for c in COMPONENTS}
        finally:
            ledger.close()
    (out / "decision_map.svg").write_text(
        render(result["trades"], counts, result["summaries"]["holdout"]),
        encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
