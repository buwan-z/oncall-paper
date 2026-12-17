"""Produce measured counts from immutable real captures and written predictions."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent
rows = []
for directory in sorted((root / "captures").glob("run*")):
    if not (directory / "metadata.json").exists(): continue
    meta = json.loads((directory / "metadata.json").read_text())
    events = json.loads((directory / "events.json").read_text())
    source = json.loads((directory / "source_ledger.json").read_text())
    registry = json.loads((directory / "registry_requests.json").read_text())
    snaps = [e for e in events if e["kind"] == "snapshot"]
    row = {"run": directory.name, "duration_seconds": meta["duration_seconds"],
           "source_attempts": len(source), "source_rpc_errors": sum(not s["rpc_ok"] for s in source),
           "snapshot_messages": len(snaps), "registry_503_responses": sum(r["status"] == 503 for r in registry),
           "normal_phase_fields": {}, "is_independent_task_sample": False}
    for app in meta["app_order"]:
        items = [i for e in snaps if e["phase"] == "normal" and e["app_id"] == app
                 for i in e["message"].get("data", []) if i["device_name"] == "d0" and i["device_status"] == "ok"]
        row["normal_phase_fields"][app] = {"observed_d0_items": len(items),
                                          "with_black": sum("black" in i.get("device_msg", {}) for i in items),
                                          "with_white": sum("white" in i.get("device_msg", {}) for i in items)}
    prediction = root / "results" / f"{directory.name}_predictions.json"
    if prediction.exists():
        p = json.loads(prediction.read_text())
        row.update({"target_connection_window_units": p["units"], "decision_counts": p["counts"],
                    "strong_baseline_agreement": p["baseline_agreement"]})
    row["interpretation"] = "fixture_failure_excluded_from_semantic_evaluation" if row["source_rpc_errors"] else "real_isolated_capture"
    rows.append(row)
(root / "results" / "run_summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n")
print(json.dumps(rows, ensure_ascii=False, indent=2))
