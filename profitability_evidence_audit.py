"""Read-only audit of committed profitability evidence; never contacts broker."""
import json
from pathlib import Path

def audit(root):
    root = Path(root)
    def load(path):
        p = root / path
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    dashboard = load("results/dashboard_data.json") or {}
    registry = load("studies/index.json") or {}
    forward = dashboard.get("forward", {})
    historical = dashboard.get("historical", {})
    count = len(registry.get("studies", []))
    return {
        "registry_count": count,
        "dashboard_registry_count": historical.get("study_registry", {}).get("count"),
        "dashboard_registry_current": count > 0 and count == historical.get("study_registry", {}).get("count"),
        "tournament_report_present": load("results/research/profitability_tournament.json") is not None,
        "historical_source_end": historical.get("source_end"),
        "public_exact_entry_fills": forward.get("exact_entry_fills"),
        "public_paired_complete_sessions": forward.get("paired_complete_sessions"),
        "public_promotion_status": forward.get("promotion", "unknown"),
        "boundary": "Committed evidence only; missing public data does not establish absent server activity. No promotion decision."
    }

if __name__ == "__main__":
    print(json.dumps(audit(Path(__file__).resolve().parent), indent=2))
