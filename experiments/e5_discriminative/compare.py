"""Frozen 17-scenario ablation and local-model comparison."""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import hashlib
import json
import time
from urllib.request import ProxyHandler, Request, build_opener

from planning import (
    BUDGETS, METHODS, PREVIOUS, PROOFS, ROOT, Replay, dataset_confirmation,
    decision, dump, load, program,
)
from cases import TOOLS
from score import eligible, grade, stats
from explanation import explanation_options, present

MODEL = "qwen3:32b"
MODEL_BUDGET = 8
MODEL_INSTRUCTIONS = (
    "你是设备订阅一线排障人员。先用 request 落到实际会话。选择能区分原因的只读检查。"
    "完整且同窗的观测才可证明无事件。已接收仍可能是字段或页面展示问题。"
    "评估所需证据见 proofs。已证实同窗运行规则漏配时，查 deployed 区分两种原因。"
    "已完成查询会提供事实和资格，只有符合目标作用域、窗口、会话的记录能用作证据。"
)
FIXTURE = PREVIOUS / "fixtures"
LABELS = [*PROOFS, "DELIVERED", "UNKNOWN"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    own = [ROOT / n for n in ("planning.py", "compare.py", "explanation.py", "PROTOCOL.md")]
    upstream = [PREVIOUS / n for n in ("cases.py", "policies.py", "score.py")]
    upstream.extend(FIXTURE / f"{name}.json" for name in ("tasks", "observations", "reference", "model_sample"))
    upstream.extend(sorted((PREVIOUS.parent / "end_to_end_e5" / "captures").glob("F*.json")))
    reference = load(FIXTURE / "reference.json")
    upstream.extend(sorted({Path(p) for row in reference.values() for p in row["source_files"]}))
    paths = own + upstream
    return {str(path.relative_to(ROOT.parent.parent)): sha(path) for path in paths}


def verify():
    expected = load(ROOT / "manifest.json")
    if inputs() != expected:
        raise ValueError("experiment inputs changed after freeze")


def dataset():
    return tuple(load(FIXTURE / f"{name}.json") for name in ("tasks", "observations", "reference"))


def offline(output):
    rows = []
    for name, (tasks, records, refs) in [("main", dataset()), ("capture_confirmation", dataset_confirmation())]:
        for case, task in tasks.items():
            for budget in BUDGETS:
                for method in METHODS:
                    _, answer, trace = program(task, records[case], method, budget)
                    rows.append({"dataset": name, "case": case, "method": method, "budget": budget,
                                 "result": answer, "selection": trace, "requests": []})
    dump(output, rows)
    print(f"{len(rows)} deterministic trajectories")


def schema(properties):
    return {"type": "object", "required": list(properties), "additionalProperties": False, "properties": properties}


def enum(values):
    return {"type": "string", "enum": list(values)}


class Local:
    def __init__(self, port):
        self.endpoint = f"http://127.0.0.1:{port}/api/chat"
        self.opener = build_opener(ProxyHandler({}))
        self.requests = []

    def call(self, instructions, facts, properties, phase):
        messages = [{"role": "system", "content": instructions},
                    {"role": "user", "content": json.dumps(facts, ensure_ascii=False, separators=(",", ":"))}]
        response_schema = schema(properties)
        options = {"temperature": 0, "seed": 3817, "num_ctx": 8192, "num_predict": 220}
        payload = {"model": MODEL, "messages": messages, "stream": False, "think": False,
                   "keep_alive": "5m", "format": response_schema, "options": options}
        row = {"step": phase, "endpoint": self.endpoint, "model": MODEL, "messages": messages,
               "response_schema": response_schema, "options": options, "error": None}
        self.requests.append(row)
        started = time.monotonic()
        try:
            req = Request(self.endpoint, json.dumps(payload, ensure_ascii=False).encode(),
                          {"Content-Type": "application/json"})
            with self.opener.open(req, timeout=65) as response:
                data = json.load(response)
            row.update(content=data["message"]["content"], stop=data.get("done_reason"),
                       prompt_tokens=data.get("prompt_eval_count"), completion_tokens=data.get("eval_count"))
            result = json.loads(row["content"])
            if not isinstance(result, dict):
                raise ValueError("expected JSON object")
            return result
        except (OSError, ValueError, KeyError, TypeError) as error:
            row["error"] = type(error).__name__
            return {}
        finally:
            row["seconds"] = time.monotonic() - started


def cards(runtime):
    return [{"id": row["id"], "usable": runtime.valid(row),
             "complete": runtime.valid(row, full=True),
             "status": row["status"], "facts": row["facts"]} for row in runtime.cache.values()]


def react(runtime, client):
    # Start from the same billed request and target-WebSocket observations as
    # the other policies. ReAct controls all subsequent query selection.
    runtime.read("request")
    if runtime.session:
        runtime.read(runtime.action("ws"))
    guide = {"task": runtime.task["question"], "proofs": PROOFS}
    for _ in range(runtime.budget - len(runtime.calls)):
        options = [key for key in runtime.options if key not in runtime.cache]
        if not options:
            break
        payload = {**guide, "remaining": runtime.budget - len(runtime.calls), "observed": cards(runtime),
                   "actions": {key: TOOLS[key.split("/")[0]] for key in options}}
        answer = client.call(MODEL_INSTRUCTIONS + "下一步选一个查询键。证据充分或只剩不可取得的观测时选 FINISH。",
                             payload, {"next": enum([*options, "FINISH"])}, "query")
        action = answer.get("next")
        if action not in options:
            break
        runtime.read(action)

    facts = {**guide, "observed": cards(runtime), "current_session": runtime.session}
    eligible_refs = [row["id"] for row in runtime.cache.values() if runtime.valid(row)]
    inspected_gaps = [key for key, row in runtime.cache.items() if not runtime.valid(row, full=True)]
    def collection(values):
        return {"type": "array", "items": enum(values)} if values else {"type": "array", "maxItems": 0}

    final = client.call(
        MODEL_INSTRUCTIONS + "工具阶段已结束。直接给标签、实际会话、支持该结论的完整引用和已查到的缺口。"
        "明确结论需引用实际请求、目标 WebSocket 及证明条件对应的记录。",
        facts, {"label": enum(LABELS), "session": enum(("s1", "s2", "none")),
                "evidence": collection(eligible_refs), "gaps": collection(inspected_gaps)}, "final",
    )
    if (final.get("label") in LABELS and final.get("session") in ("s1", "s2", "none")
            and isinstance(final.get("evidence"), list) and isinstance(final.get("gaps"), list)
            and all(isinstance(k, str) and k in eligible_refs for k in final["evidence"])
            and all(isinstance(k, str) and k in inspected_gaps for k in final["gaps"])):
        raw = runtime.result(final["label"], final["evidence"], final["gaps"], stop="model_finish")
        raw["session"] = None if final["session"] == "none" else final["session"]
    else:
        raw = runtime.result("INVALID", stop="invalid")

    # Same verifier as the program planners. It may assemble proof from actual
    # tool returns, and cannot add a tool call or make missing evidence present.
    checked, options = decision(runtime)
    if checked is None:
        bound_options = {key for key in inspected_gaps
                         if "/" not in key or key.endswith("/" + str(runtime.session))}
        checked = runtime.result("UNKNOWN", gaps=bound_options or options,
                                 stop="insufficient" if bound_options else "budget")
    return raw, checked


def explain(client, result):
    prompt = explanation_options(result)
    reply = client.call("选择面向应用使用者的解释顺序和最应该前置的证据。结论、所查事实和建议由程序生成。",
                        prompt, {"style": enum(prompt["styles"]),
                                 "focus": enum([*prompt["evidence"], "none"])}, "explain")
    return present(result, reply)


def episode(case, task, observations, port):
    client = Local(port)
    runtime = Replay(task, observations, MODEL_BUDGET)
    raw, checked = react(runtime, client)
    methods = [("react_raw", raw), ("react_verified", checked)]
    methods.extend((name, program(task, observations, name, MODEL_BUDGET)[1]) for name in METHODS)
    assessments, presentations = [], {}
    evidence_only = {}
    # Each distinct verified result gets the same local explainer. Equivalent
    # proof packets share the real request and all methods retain their output.
    for method, result in methods:
        analysis_requests = client.requests.copy() if method.startswith("react") else []
        if method != "react_raw":
            packet = explanation_options(result)
            fingerprint = json.dumps(packet, ensure_ascii=False, sort_keys=True)
            if fingerprint not in evidence_only:
                length = len(client.requests)
                presentation = explain(client, result)
                evidence_only[fingerprint] = (presentation, client.requests[length])
            presentation, request = evidence_only[fingerprint]
            presentations[method] = presentation
            analysis_requests.append(request)
        assessments.append({"dataset": "model", "case": case, "method": method, "budget": MODEL_BUDGET,
                            "result": result, "requests": analysis_requests})
    return {"case": case, "rows": assessments, "explanations": presentations, "requests": client.requests}


def model(output, ports):
    tasks, observations, refs = dataset()
    chosen = load(FIXTURE / "model_sample.json")
    if {refs[case]["family"] for case in chosen if refs[case]["variant"] == "fault"} != {
        ref["family"] for ref in refs.values()
    }:
        raise ValueError("model subset does not cover all fault kinds")
    for port in ports:
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/tags", timeout=3) as response:
            models = json.load(response).get("models", [])
        if MODEL not in {item.get("name") for item in models}:
            raise RuntimeError(f"the frozen local model is not available on port {port}")
    episodes = load(output) if output.exists() else {}
    remaining = [case for case in chosen if case not in episodes]
    with ThreadPoolExecutor(max_workers=len(ports)) as pool:
        futures = {}
        for port, case in zip(ports, remaining):
            futures[pool.submit(episode, case, tasks[case], observations[case], port)] = port
        pending = iter(remaining[len(ports):])
        while futures:
            future = next(as_completed(futures))
            port = futures.pop(future)
            result = future.result()
            episodes[result["case"]] = result
            dump(output, episodes)
            react_row = next(row for row in result["rows"] if row["method"] == "react_verified")
            print(f"{len(episodes)}/{len(chosen)} port={port} {refs[result['case']]['family']} "
                  f"{refs[result['case']]['variant']} react={react_row['result']['label']}", flush=True)
            following = next(pending, None)
            if following is not None:
                futures[pool.submit(episode, following, tasks[following], observations[following], port)] = port


def summarize(offline_file, model_file, output):
    datasets = {"main": dataset(), "capture_confirmation": dataset_confirmation(), "model": dataset()}
    batches = load(offline_file)
    episodes = load(model_file) if model_file else {}
    batches.extend(row for episode in episodes.values() for row in episode["rows"])
    summaries = defaultdict(list)
    details = []
    for row in batches:
        tasks, observations, refs = datasets[row["dataset"]]
        case = row["case"]
        result = grade(tasks[case], observations[case], refs[case], row)
        result["dataset"] = row["dataset"]
        prefix = (row["dataset"], row["budget"], row["method"])
        for dimension in ("all", result["variant"], result["source"]):
            summaries[(*prefix, dimension)].append(result)
        details.append(result)
    paired = {}
    for key, rows in summaries.items():
        dataset_name, limit, method, dimension = key
        if method != "discriminative":
            continue
        base = {r["case"]: r for r in summaries[(dataset_name, limit, "strong_rule", dimension)]}
        comparisons = [(base[row["case"]], row) for row in rows]
        joint = [(a,b) for a,b in comparisons if a["correct"] and b["correct"]]
        paired["/".join(map(str, key))] = {
            "joint_n": len(joint), "strong_queries": sum(a["queries"] for a,b in joint),
            "candidate_queries": sum(b["queries"] for a,b in joint),
            "candidate_wins": sum(b["correct"] and not a["correct"] for a,b in comparisons),
            "candidate_losses": sum(a["correct"] and not b["correct"] for a,b in comparisons),
        }
    real = [r for item in episodes.values() for r in item["requests"]]
    dump(output, {"metrics": {"/".join(map(str, key)): stats(items) for key,items in summaries.items()},
                  "paired": paired, "details": details,
                  "actual_local_requests": len(real),
                  "actual_local_tokens": sum((r.get("prompt_tokens") or 0)
                                             + (r.get("completion_tokens") or 0) for r in real),
                  "actual_local_failures": sum(r["error"] is not None for r in real),
                  "model_episodes": len(episodes)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("freeze", "offline", "model", "summary"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--offline", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--ports", type=int, nargs="+", choices=(11434,11435), default=[11434,11435])
    args = parser.parse_args()
    if args.mode == "freeze":
        manifest = ROOT / "manifest.json"
        if manifest.exists():
            verify()
        else:
            dump(manifest, inputs())
    else:
        verify()
        if args.mode == "offline":
            offline(args.output)
        elif args.mode == "model":
            model(args.output, args.ports)
        else:
            summarize(args.offline, args.model, args.output)
