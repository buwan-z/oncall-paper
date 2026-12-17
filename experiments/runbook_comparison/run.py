"""Run deterministic ablations and actual local Qwen comparisons."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
import time
from urllib.request import ProxyHandler, Request, build_opener

from cases import ROOT, TOOLS, dump, load
from policies import PROOFS, Replay, execute

MODEL = "qwen3:32b"
ENDPOINT = "http://127.0.0.1:11434/api/chat"
MODEL_BUDGET = 8
OFFLINE = ("strong_rule", "broad", "fixed", "scoped", "no_binding", "no_coverage", "scoped_gate", "strong_rule_gate")
LLM = ("runbook_qwen", "scoped_qwen_pick", "raw_qwen_final", "compact_qwen_final")
LABELS = [*PROOFS, "DELIVERED", "UNKNOWN"]
ANSWER_PROPERTIES = {"label": {"type": "string", "enum": LABELS},
                     "session": {"type": "string", "enum": ["s1", "s2", "none"]},
                     "evidence": {"type": "array", "items": {"type": "string"}},
                     "gaps": {"type": "array", "items": {"type": "string"}}}
SYSTEM = (
    "你是一线设备订阅值班员。证据必须是已查到的工具记录ID。请求用于绑定实际客户端会话。"
    "空抽样和工具失败不能支持全窗的不存在。必需证据不足要指出缺哪项，预算不足也须如实报告。"
    "DELIVERED只证明目标会话已接收。UNKNOWN表示没有足够证据。"
)
RUNBOOK_PATH = ROOT.parent.parent / "设备实时订阅历史排障案例分类.md"


def runbook_text():
    body = RUNBOOK_PATH.read_text().split("## 作为论文测试集的意义与做法", 1)[0]
    lines = [line for line in body.splitlines() if not line.startswith("有只读权限时")]
    return re.sub(r"\[[^\]]+\]\([^\n)]+\)", "", "\n".join(lines))


def schema(properties):
    return {"type": "object", "required": list(properties), "additionalProperties": False,
            "properties": properties}


def send(messages, properties, attempts, step):
    options = {"temperature": 0, "seed": 3817, "num_ctx": 12288, "num_predict": 300}
    payload = {"model": MODEL, "stream": False, "think": False, "keep_alive": "10m",
               "messages": messages, "format": schema(properties), "options": options}
    last = {}
    for retry in range(2):
        call = Request(ENDPOINT, json.dumps(payload, ensure_ascii=False).encode(),
                       {"Content-Type": "application/json"})
        started = time.monotonic()
        row = {"step": step, "retry": retry, "endpoint": ENDPOINT, "messages": messages, "error": None,
               "options": options, "response_schema": payload["format"]}
        try:
            with build_opener(ProxyHandler({})).open(call, timeout=90) as response:
                data = json.load(response)
            row.update(content=data["message"]["content"], stop=data.get("done_reason"),
                       prompt_tokens=data.get("prompt_eval_count"), completion_tokens=data.get("eval_count"))
            result = json.loads(row["content"])
            if not isinstance(result, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError, KeyError, TypeError) as error:
            row["error"] = f"{type(error).__name__}: {error}"
            result = {}
        row["seconds"] = time.monotonic() - started
        attempts.append(row)
        last = result
        if row["error"] is None or "content" in row:
            break
    return last


def messages(system, payload):
    return [{"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


def fact_cards(replay, compact):
    if not compact:
        return list(replay.cache.values())
    cards = []
    for row in replay.cache.values():
        scope_ok = row["scope"] == replay.task["scope"] and row["epoch"] == replay.task["epoch"]
        cards.append({"id": row["id"], "same_scope_epoch": scope_ok,
                      "window": row["window"], "coverage": row["coverage"], "status": row["status"],
                      "facts": row["facts"]})
    return cards


def payload_for(replay, compact=True):
    return {"task": replay.task, "confirmed_session": replay.session,
            "observations": fact_cards(replay, compact), "valid_labels": LABELS}


def model_result(replay, prediction):
    valid = (prediction.get("label") in LABELS and prediction.get("session") in ("s1", "s2", "none")
             and all(isinstance(prediction.get(name), list) and
                     all(isinstance(k, str) for k in prediction[name]) for name in ("evidence", "gaps")))
    if not valid:
        return replay.result("INVALID", stop="invalid")
    result = replay.result(prediction["label"], set(prediction["evidence"]), set(prediction["gaps"]),
                           stop="model_finish")
    result["session"] = prediction["session"] if prediction["session"] != "none" else None
    actual_gaps = any(action in replay.cache and not replay.valid(replay.cache[action], full=True)
                      for action in result["gaps"])
    if result["label"] == "UNKNOWN" and replay.budget == len(replay.cache) and not actual_gaps:
        result["stop"] = "budget"
    return result


def runbook_agent(replay, attempts, guide):
    instructions = (SYSTEM + "每一步根据 Runbook 选择动作。最终作答时，引用同一会话的实际请求以及支持结论的记录。\n" + guide)
    for _ in range(MODEL_BUDGET):
        options = [key for key in replay.options if key not in replay.cache]
        payload = payload_for(replay)
        payload["tools"] = {key: TOOLS[key.split("/")[0]] for key in options}
        payload["remaining_queries"] = replay.budget - len(replay.cache)
        response = send(messages(instructions + "\n选择一个查询键，证据已够时选择 FINISH。", payload),
                        {"next": {"type": "string", "enum": options + ["FINISH"]}}, attempts, "query")
        action = response.get("next")
        if action not in options:
            break
        replay.read(action)
    reply = send(messages(instructions + "\n现在只输出最终结论和引用。", payload_for(replay)),
                 ANSWER_PROPERTIES, attempts, "final")
    return model_result(replay, reply)


def local(case, task, records, policy, guide):
    replay = Replay(task, records, MODEL_BUDGET)
    attempts = []
    advice = None
    if policy == "runbook_qwen":
        result = runbook_agent(replay, attempts, guide)
    elif policy == "scoped_qwen_pick":
        def recommend(runtime, states, options):
            nonlocal advice
            payload = payload_for(runtime)
            payload["candidate_gaps"] = {name: sorted(state.missing) for name, state in states.items()}
            payload["options"] = {key: TOOLS[key.split("/")[0]] for key in options}
            out = send(messages(SYSTEM + "只在合法选项中挑最能立即区分候选的下一项，优先已有证据触发的分支。", payload),
                       {"next": {"type": "string", "enum": options}}, attempts, "one_query_choice")
            advice = out.get("next")
            return advice
        result = execute(replay, "scoped", recommend)
    else:
        execute(replay, "scoped")
        payload = payload_for(replay, policy == "compact_qwen_final")
        reply = send(messages(SYSTEM + "\n根据已取得观测输出结论与依据。\n" + guide, payload),
                     ANSWER_PROPERTIES, attempts, "final")
        result = model_result(replay, reply)
    return {"case": case, "method": policy, "budget": MODEL_BUDGET, "result": result,
            "advice": advice, "requests": attempts}


def dataset():
    return [load(ROOT / "fixtures" / f"{name}.json") for name in ("tasks", "observations")]


def offline(output):
    tasks, records = dataset()
    rows = []
    for case, task in tasks.items():
        for budget in (4, 6, 8, 12):
            for policy in OFFLINE:
                replay = Replay(task, records[case], budget)
                rows.append({"case": case, "method": policy, "budget": budget,
                             "result": execute(replay, policy), "requests": []})
    dump(output, rows)
    print(f"{len(rows)} deterministic trajectories", flush=True)


def model(output, workers, selection):
    tasks, records = dataset()
    guide = runbook_text()
    rows = load(output) if output.exists() else []
    done = {(row["case"], row["method"]) for row in rows}
    cases = load(selection)
    if len(set(cases)) != len(cases) or not set(cases) <= tasks.keys():
        raise ValueError("bad model sample")
    jobs = [(case, policy) for case in cases for policy in LLM if (case, policy) not in done]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(local, case, tasks[case], records[case], policy, guide) for case, policy in jobs]
        for future in as_completed(futures):
            row = future.result()
            rows.append(row)
            dump(output, rows)
            print(f"{len(rows):3d}/{len(cases) * len(LLM)} {row['method']:20s} {row['case']} "
                  f"{row['result']['label']:25s} {row['result']['queries']}q {len(row['requests'])}m",
                  flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("offline", "model"))
    parser.add_argument("--output", required=True, type=type(ROOT))
    parser.add_argument("--selection", type=type(ROOT), default=ROOT / "fixtures" / "model_sample.json")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--port", type=int, choices=(11434, 11435), default=11434)
    args = parser.parse_args()
    ENDPOINT = f"http://127.0.0.1:{args.port}/api/chat"
    if args.mode == "offline":
        offline(args.output)
    else:
        model(args.output, args.workers, args.selection)
