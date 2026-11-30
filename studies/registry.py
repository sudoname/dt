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
        if ":" in source:
            commit, path = source.split(":", 1)
            link = f"https://github.com/sudoname/dt/blob/{commit}/{path}"
        else:
            link = "../" + source
        cells = [f"[{row['id']}]({link})", *(row[k] for k in
                 ("date", "hypothesis", "window", "cost", "headline", "verdict"))]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    studies = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))["studies"]
    (ROOT / "REGISTRY.md").write_text(render(studies), encoding="utf-8")
