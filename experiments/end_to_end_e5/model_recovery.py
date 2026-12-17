"""Sensitivity run: one finalization request for each previously invalid trajectory."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from common import ROOT, dump, load
from model_run import LOCAL_ENDPOINT, LOCAL_MODEL, LocalModel, base_messages, parse_final
from run import verify

FINAL_ONLY = ("只用已取得的观测完成最后判读。没有剩余工具调用。直接返回一个 JSON 对象，"
              "顶层键为 label、session、evidence、gaps。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "results" / "local_model_run.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("refusing to overwrite recovery results")
    fixtures = ROOT / "fixtures"
    verify(fixtures)
    first = load(args.input)
    if first["endpoint"] != LOCAL_ENDPOINT or len(first["rows"]) != 36:
        raise ValueError("recovery requires the completed registered local comparison")
    tasks = load(fixtures / "tasks.json")
    attempts = defaultdict(list)
    for row in first["request_records"]:
        attempts[row["tag"]].append(row)
    model = LocalModel(LOCAL_MODEL, max_requests=36)
    rows = []

    def checkpoint():
        dump(args.output, {"split": first["split"], "mode": "local_model_finalization_sensitivity",
                           "rows": rows, "request_records": model.records, "endpoint": LOCAL_ENDPOINT,
                           "base_run": args.input.name})

    for row in first["rows"]:
        case, result = row["case"], row["result"]
        if result["label"] == "INVALID":
            policy = result["method"].removesuffix("_llm")
            tag = f"{case}/{policy}"
            messages = base_messages(tasks[case], "strong_rule",
                                     (call["record"] for call in result["calls"] if call["leaf"]))
            messages.append({"role": "user", "content": json.dumps({"final_only": FINAL_ONLY}, ensure_ascii=False)})
            recovered = model.complete(messages, f"{tag}/finalize")
            result = parse_final(recovered, result["calls"], result["queries"], policy, [*attempts[tag], recovered])
        rows.append({**row, "result": result})
        checkpoint()


if __name__ == "__main__":
    main()
