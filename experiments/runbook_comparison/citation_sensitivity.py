"""Local post-hoc sensitivity with a stronger, task-agnostic citation protocol."""
from argparse import ArgumentParser
from pathlib import Path

from cases import ROOT, dump, load
from policies import PROOFS, Replay, execute
from run import ANSWER_PROPERTIES, MODEL_BUDGET, messages, model_result, payload_for, send
import run

def compare(port, output):
    run.ENDPOINT = f"http://127.0.0.1:{port}/api/chat"
    tasks, observations, eligible = [load(ROOT / "fixtures" / f"{name}.json")
                                     for name in ("tasks", "observations", "citation_sample")]
    rows = load(output) if output.exists() else []
    done = {r["case"] for r in rows}
    for case in eligible:
        if case in done:
            continue
        scope = Replay(tasks[case], observations[case], MODEL_BUDGET)
        execute(scope, "scoped")
        payload = payload_for(scope)
        payload["all_declared_diagnosis_conditions"] = PROOFS
        candidates = sorted(row["id"] for row in scope.cache.values() if scope.valid(row))
        answer_schema = {
            **ANSWER_PROPERTIES,
            "evidence": {"type": "array", "items": {"type": "string", "enum": candidates}},
            "gaps": {"type": "array", "items": {"type": "string", "enum": sorted(scope.cache)}},
        }
        prompt = ("先按通用结论条件独立选标签。如果确定结论，请核对证据数组包含实际 request、"
                  "目标会话 ws 和该结论所用的每一项工具记录。若有比较，两个操作数都要引用。"
                  "只复制已有记录ID，不附带解释。覆盖不完整时不能确认整窗无数据。"
                  "DELIVERED要求同一目标会话有交付见证。未知请列出查过而不充分的工具。")
        requests = []
        reply = send(messages(prompt, payload), answer_schema, requests, "final_strict_citation")
        rows.append({"case": case, "method": "citation_qwen_final", "budget": MODEL_BUDGET,
                     "result": model_result(scope, reply), "requests": requests})
        dump(output, rows)
        print(case, rows[-1]["result"]["label"], flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--port", type=int, choices=(11434, 11435), default=11434)
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "citation_sensitivity.json")
    args = parser.parse_args()
    compare(args.port, args.output)
