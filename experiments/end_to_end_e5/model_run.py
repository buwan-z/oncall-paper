"""Preview and optionally run the frozen 12-task model comparison."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import time
from urllib import error, request
from urllib.parse import urlparse

from common import ROOT, TOOLS, Replay, action_catalog, dump, load
from planner import GOALS, run_case
from run import verify

BUDGET = 12
MAX_ATTEMPTS = BUDGET + 1
POLICIES = ("strong_rule", "evidence_graph", "react")
INSTRUCTIONS = (
    "诊断目标会话的设备数据。证据必须对应当前作用域、对象、会话时代和时间窗口。"
    "完整观察才能支持未发送、未收到或不存在。旧版本、过期关系和记录不可用各有不同含义。规则里的 mismatch 表示发送端和 Mapper 的 Broker 不同，incompatible 表示实际构建与批准构建不同且协议不满足要求。"
    "已部署配置、运行时配置、客户端实际请求分别核对。实际数据正常时，告警或构建差异本身不足以确认数据故障。"
    "输出 JSON，不猜测未观察事实。可接受标签和证据语义见提供的 goals。"
)
SCHEMA = {"label": list(GOALS) + ["UNKNOWN"], "session": "目标会话 ID 或 null",
          "evidence": ["已取得的记录 ID"], "gaps": ["未获得充分证据的合法查询键"]}


def base_messages(task, policy, observations=()):
    reactive = policy == "react"
    instruction = ("每次返回 {\"action\":\"tool\",\"key\":\"可用查询键\"}，或返回包含 label 等字段的最终 JSON。"
                   if reactive else "从给定的已取得观测生成最终诊断 JSON。")
    payload = {"task": task, "tool_descriptions": TOOLS, "goals": GOALS,
               "output": SCHEMA, "max_queries": BUDGET}
    if reactive:
        payload["actions"] = action_catalog(task)
    else:
        payload["observations"] = list(observations)
    return [{"role": "system", "content": INSTRUCTIONS + instruction},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


LOCAL_ENDPOINT = "http://127.0.0.1:11434/api/chat"
LOCAL_MODEL = "qwen3:32b"


class LocalModel:
    """Ollama with an explicit loopback destination and no configured proxy."""
    def __init__(self, model=LOCAL_MODEL, max_requests=180):
        self.name = model
        self.max_requests = max_requests
        self.records = []
        self.opener = request.build_opener(request.ProxyHandler({}))

    def complete(self, messages, tag):
        if len(self.records) >= self.max_requests:
            raise RuntimeError("local request budget exhausted")
        started = time.perf_counter()
        parameters = {"model": self.name, "messages": messages, "stream": False, "think": False,
                      "format": "json", "keep_alive": "3m",
                      "options": {"temperature": 0, "seed": 3817, "num_ctx": 12288, "num_predict": 1024}}
        row = {"request_index": len(self.records) + 1, "tag": tag,
               "messages": [dict(message) for message in messages], "model": self.name,
               "content": None, "parsed": None, "usage": None, "error": None}
        self.records.append(row)
        payload = json.dumps(parameters, ensure_ascii=False).encode()
        req = request.Request(LOCAL_ENDPOINT, payload, {"Content-Type": "application/json"}, method="POST")
        try:
            with self.opener.open(req, timeout=60) as response:
                data = json.load(response)
            row["finish_reason"] = data.get("done_reason")
            if isinstance(data.get("prompt_eval_count"), int) and isinstance(data.get("eval_count"), int):
                row["usage"] = {"prompt_tokens": data["prompt_eval_count"],
                                "completion_tokens": data["eval_count"],
                                "total_tokens": data["prompt_eval_count"] + data["eval_count"]}
            row["content"] = data["message"]["content"]
            parsed = json.loads(row["content"])
            if not isinstance(parsed, dict):
                raise ValueError("response is not a JSON object")
            row["parsed"] = parsed
        except (error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
            row["error"] = type(exc).__name__
        finally:
            row["latency"] = time.perf_counter() - started
        return row


def bounded_adapter(endpoint, model, max_requests):
    address = urlparse(endpoint)
    if (address.scheme != "https" and not (address.scheme == "http" and
                                           address.hostname in {"localhost", "127.0.0.1", "::1"})):
        raise ValueError("use an HTTPS endpoint or a local loopback model")
    if address.username or address.password or address.query or address.fragment or not address.hostname:
        raise ValueError("endpoint must be a plain URL without credentials or parameters")
    if not endpoint.rstrip("/").endswith("/chat/completions"):
        raise ValueError("supply the complete chat completions endpoint")
    if not 1 <= max_requests <= 12 * (2 + MAX_ATTEMPTS):
        raise ValueError("request cap outside E5 protocol")
    credential = os.environ.get("E5_MODEL_API_KEY")
    if not credential:
        raise ValueError("E5_MODEL_API_KEY is required for an authorized run")
    location = ROOT.parent / "sop_graph_mvp" / "llm_adapter.py"
    spec = importlib.util.spec_from_file_location("e5_existing_llm_adapter", location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Adapter(module.RealLLM):
        def _configuration(self):
            return endpoint, model, credential

    return Adapter(max_requests=max_requests, max_tokens=4096)


def parse_final(reply, calls, queries, policy, attempts):
    parsed = reply.get("parsed")
    allowed = set(GOALS) | {"UNKNOWN"}
    valid = (not reply.get("error") and isinstance(parsed, dict)
             and isinstance(parsed.get("label"), str) and parsed["label"] in allowed
             and (parsed.get("session") is None or isinstance(parsed["session"], str))
             and all(isinstance(parsed.get(field), list) and
                     all(isinstance(item, str) for item in parsed[field]) for field in ("gaps", "evidence")))
    if not valid:
        parsed = {"label": "INVALID", "session": None, "evidence": [], "gaps": []}
    usage = [record["usage"] for record in attempts if isinstance(record.get("usage"), dict)]
    return {
        "method": policy + "_llm", "label": parsed["label"], "session": parsed.get("session"),
        "evidence": parsed["evidence"], "gaps": parsed["gaps"], "calls": calls, "queries": queries,
        "stop": "invalid" if not valid else ("budget" if parsed["label"] == "UNKNOWN"
                                             and queries == BUDGET else "model_finish"),
        "model_attempts": len(attempts), "usage_records": len(usage),
        "total_tokens_known": sum(row.get("total_tokens", 0) for row in usage),
    }


def run_react(task, records, model, tag, checkpoint):
    replay = Replay(task, records, BUDGET)
    messages = base_messages(task, "react")
    attempts = []
    for _ in range(MAX_ATTEMPTS):
        messages.append({"role": "user", "content": f"剩余真实查询次数 {BUDGET - replay.queries}。"})
        record = model.complete(messages, tag)
        attempts.append(record)
        checkpoint()
        reply = record.get("parsed")
        if not isinstance(reply, dict) or reply.get("action") != "tool":
            return parse_final(record, replay.calls, replay.queries, "react", attempts)
        messages.append({"role": "assistant", "content": record["content"]})
        action = reply.get("key")
        if not isinstance(action, str) or action not in replay.catalog or replay.queries >= BUDGET:
            response = {"error": "query unavailable or tool budget exhausted"}
        else:
            response = replay.call(action)
        messages.append({"role": "user", "content": json.dumps(response, ensure_ascii=False)})
    return parse_final({}, replay.calls, replay.queries, "react", attempts)


def study(fixtures, output, model=None, endpoint=None):
    verify(fixtures)
    tasks, records, cases = (load(fixtures / name) for name in ("tasks.json", "observations.json", "model_sample.json"))
    index = load(fixtures / "index.json")
    if len(set(cases)) != 12 or any(index[case] != "test" for case in cases):
        raise ValueError("model comparison requires 12 distinct held-out tasks")
    preview, rows = [], []
    if output.exists():
        raise ValueError("refusing to overwrite previous model material or results")

    def checkpoint():
        dump(output, {"split": "test", "mode": "actual_model_frozen_replay", "rows": rows,
                      "request_records": model.records, "endpoint": endpoint})

    for turn, case in enumerate(cases):
        order = POLICIES[turn % 3:] + POLICIES[:turn % 3]
        for policy in order:
            tag = f"{case}/{policy}"
            task = tasks[case]
            if policy == "react":
                if model:
                    result = run_react(task, records[case], model, tag, checkpoint)
                else:
                    preview.append({"tag": tag, "messages": base_messages(task, policy)})
                    continue
            else:
                offline = run_case(task, records[case], policy, BUDGET)
                messages = base_messages(task, policy, (c["record"] for c in offline["calls"] if c["leaf"]))
                if model:
                    reply = model.complete(messages, tag)
                    result = parse_final(reply, offline["calls"], offline["queries"], policy, [reply])
                else:
                    preview.append({"tag": tag, "messages": messages})
                    continue
            rows.append({"case": case, "budget": BUDGET, "result": result})
            checkpoint()
    if model is None:
        dump(output, {"mode": "preview_only", "cases": cases, "initial_requests": preview,
                      "max_requests": 12 * (len(POLICIES) - 1 + MAX_ATTEMPTS)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=type(ROOT), default=ROOT / "fixtures")
    parser.add_argument("--output", type=type(ROOT), required=True)
    channel = parser.add_mutually_exclusive_group()
    channel.add_argument("--send", action="store_true")
    channel.add_argument("--local", action="store_true")
    parser.add_argument("--endpoint")
    parser.add_argument("--model")
    parser.add_argument("--max-requests", type=int)
    args = parser.parse_args()
    adapter = None
    endpoint = args.endpoint
    if args.local:
        if args.endpoint or args.max_requests:
            parser.error("--local uses the fixed loopback endpoint and frozen request cap")
        endpoint = LOCAL_ENDPOINT
        adapter = LocalModel(args.model or LOCAL_MODEL)
    if args.send:
        if not (args.endpoint and args.model and args.max_requests):
            parser.error("--send requires --endpoint, --model, and --max-requests")
        adapter = bounded_adapter(args.endpoint, args.model, args.max_requests)
    study(args.fixtures, args.output, adapter, endpoint)
