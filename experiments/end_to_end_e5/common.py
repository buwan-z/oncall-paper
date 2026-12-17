"""Shared JSON and replay interface. Runtime modules never load the scoring reference."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOOLS = {
    "request": "客户端实际请求与会话",
    "ws": "目标会话的原始 WebSocket 观察",
    "rules": "应用运行时订阅查询",
    "deployed": "已部署的订阅配置",
    "source": "设备/模拟器的发送与触发记录",
    "registry": "目标通道发现查询",
    "producer": "候选 Producer 实例运行状态",
    "broker": "设备发送端的 Broker 配置",
    "mapper": "候选 Mapper 实例的输入配置",
    "release": "环境批准的构建及所需协议",
    "build": "候选 Consumer 的实际构建",
}


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    pending.replace(path)


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def id_for(kind, *parts):
    return kind + "-" + digest(parts)[:12]


def key(tool, subject):
    return tool + "/" + subject


def action_catalog(task):
    """Expose all declared targets, including stale candidates, to every method."""
    subjects = {
        "request": [task["client"]], "rules": [task["application"]],
        "deployed": [task["application"]], "source": [task["device"]],
        "registry": [task["device"]], "broker": [task["device"]],
        "release": [task["application"]],
    }
    for tool, position in (("ws", "session"), ("producer", "producer"),
                           ("mapper", "mapper"), ("build", "consumer")):
        subjects[tool] = sorted({path[position] for path in task["graph"]["paths"]})
    return {key(tool, subject): {"tool": tool, "subject": subject}
            for tool, values in subjects.items() for subject in values}


class Replay:
    def __init__(self, task, records, budget):
        self.catalog = action_catalog(task)
        self.records = records
        self.budget = budget
        self.calls = []
        self.cache = {}

    @property
    def queries(self):
        return len(self.cache)

    def call(self, action):
        if action not in self.catalog:
            raise ValueError("unknown action")
        if action in self.cache:
            row = self.cache[action]
            self.calls.append({"action": action, "leaf": False, "record": row})
            return row
        if self.queries >= self.budget:
            raise ValueError("tool budget exhausted")
        row = self.records[action]
        self.cache[action] = row
        self.calls.append({"action": action, "leaf": True, "record": row})
        return row
