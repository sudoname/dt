"""Render the study register from the reviewable JSON index."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULE = """Any future claim of an edge must disclose the number of prior studies and
all hypotheses and variants inspected in the relevant family, including the
current claim. Report the raw p-value, family size m, and a multiple-testing
adjustment at least as conservative as Bonferroni, p_adj = min(1, m × p).
A registry row can cover many tests. Descriptive diagnostics and repeated
reports of one experiment should be identified explicitly. Historical
significance cannot promote a strategy."""


def render(studies):
    lines = ["# Study registry", "", RULE, "",
             f"{len(studies)} registered studies and diagnostics. Dates without a run timestamp use the first artifact or protocol commit.",
             "", "| Study | Date | Hypothesis | Data window | Cost basis | Headline result | Verdict |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in studies:
        source = row["source"]
        if row.get("registration", {}).get("protocol"):
            link = "../" + row["registration"]["protocol"]
            if link.startswith("../studies/"):
                link = link.removeprefix("../studies/")
        elif ":" in source:
            commit, path = source.split(":", 1)
            link = f"https://github.com/sudoname/dt/blob/{commit}/{path}"
        else:
            link = "../" + source
        cells = [f"[{row['id']}]({link})", *(row[k] for k in
                 ("date", "hypothesis", "window", "cost", "headline", "verdict"))]
        lines.append("| " + " | ".join(cells) + " |")
    for row in studies:
        registration = row.get("registration")
        if registration and registration.get("protocol"):
            lines.extend(["", f"## Registration for {row['id']} (Study 10 / PR #10)", "",
                          f"Prior registry entries: {registration['prior_registry_entries']}", "",
                          f"Protocol SHA-256: `{registration['protocol_sha256']}`", "",
                          "Frozen rules and analysis plan: [ORB_945_FILTERED_SPEC.md](ORB_945_FILTERED_SPEC.md).",
                          "Historical calibration is spent; only Arm 4 on independently verified fresh dates >= 2026-03-16 through its 40th traded session can be eligible. Bonferroni m = 32."])
        elif registration:
            lines.extend(["", f"## Registration for {row['id']}", ""])
            if row.get("holdout_quarantine"):
                lines.extend(["**Holdout quarantine:** 2026-01-01 through 2026-03-13 (49 complete sessions) is **spent / in-sample** for all future ORB variants. It may be replayed only as historical calibration, never as independent holdout evidence.", ""])
            lines.extend([f"Prior registry entries: {registration['prior_registry_entries']}",
                          "", f"Protocol SHA-256: `{registration['protocol_sha256']}`",
                          "", f"Frozen rules SHA-256: `{registration['frozen_rules_sha256']}`",
                          "", registration["frozen_rules"], "", registration["analysis_plan"],
                          "", "### Replay accounting fixed before the run", ""])
            lines.extend(f"- {note}" for note in registration["accounting"])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    studies = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))["studies"]
    (ROOT / "REGISTRY.md").write_text(render(studies), encoding="utf-8")
