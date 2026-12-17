"""Only this scoring process reads gold, after all predictions are written."""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--predictions", type=Path, required=True)
p.add_argument("--gold", type=Path, required=True)
p.add_argument("--output", type=Path, required=True)
a = p.parse_args()
pred = json.loads(a.predictions.read_text())
gold = json.loads(a.gold.read_text())
indexed = {r["id"]: r for r in pred["results"]}
assert set(indexed) == {r["id"] for r in gold}, "prediction/gold unit mismatch"
output = {"units": len(gold), "provenance": "synthetic_handwritten_checker_boundary_cases",
          "not_real_system_or_generalization_evidence": True, "methods": {}}
for method in ("checker", "strong_rule_baseline"):
    counts = {"correct": 0, "content_violations": 0, "detected_content_violations": 0,
              "normal_cases": 0, "false_content_alarms_on_normal": 0, "unknown_expected": 0,
              "unknown_correct": 0}
    for row in gold:
        actual = indexed[row["id"]][method]["status"]
        expected = row["expected"]
        counts["correct"] += actual == expected
        if expected == "CONTENT_VIOLATION":
            counts["content_violations"] += 1
            counts["detected_content_violations"] += actual == expected
        if expected == "OBSERVED_PASS":
            counts["normal_cases"] += 1
            counts["false_content_alarms_on_normal"] += actual == "CONTENT_VIOLATION"
        if expected == "UNKNOWN":
            counts["unknown_expected"] += 1
            counts["unknown_correct"] += actual == "UNKNOWN"
    output["methods"][method] = counts
a.output.write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n")
print(json.dumps(output, ensure_ascii=False))
