"""Freeze source observations and separate operational references for F01–F17."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
E5 = ROOT.parent / "end_to_end_e5"
sys.path.append(str(E5))
from common import dump, id_for, load
from freeze import captured_values, check_capture

FAMILIES = {
    "F01": ("RULE_MISSING", "deployed"), "F02": ("WRONG_APP", "request"),
    "F03": ("RULE_NOT_LOADED", "deployed"), "F04": ("FIELD_MISMATCH", "contract"),
    "F05": ("SOURCE_IDLE", "source"), "F06": ("BROKER_MISMATCH", "mapper"),
    "F07": ("BROKER_MAPPER_REJECT", "broker"), "F08": ("DMI_REJECT", "dmi"),
    "F09": ("REGISTRY_FAILURE", "registry"), "F10": ("PRODUCER_CONSUMER_LINK", "consumer"),
    "F11": ("WS_ROUTE_ERROR", "ingress"), "F12": ("APPLICATION_DISPLAY", "application"),
    "F13": ("PRODUCER_DOWN", "producer"), "F14": ("NODE_EDGE_DOWN", "edge"),
    "F15": ("RESOURCE_EVICTION", "node"), "F16": ("CONSUMER_DOWN", "consumer"),
    "F17": ("BUILD_MISMATCH", "release"),
}
TOOLS = {
    "request": "客户端实际应用、会话与处理实例，及路由",
    "ws": "目标 WebSocket 握手结果、样本、可见错误",
    "rules": "目标应用的运行时完整订阅规则",
    "deployed": "目标应用已部署订阅配置",
    "contract": "目标会话实际生效的字段契约",
    "source": "目标源的触发、尝试、接受与发送目的地",
    "registry": "目标通道注册地址查询",
    "broker": "Broker 是否接到目标事件和投递状态",
    "mapper": "Mapper 实际订阅端点与该事件上报结果",
    "dmi": "DMI 对目标事件的响应",
    "producer": "目标 Producer 运行状态和事件发布见证",
    "consumer": "Consumer 实际后端状态、目标订阅错误及阶段证据",
    "ingress": "实际与应访问入口及同窗握手对照",
    "application": "客户端处理目标样本的展示或解析记录",
    "node": "目标节点条件、资源事件和实例状态",
    "edge": "目标边端运行与转发状态",
    "build": "运行构建与协议",
    "release": "批准的构建及必需协议",
}
BOUND = {"ws", "contract", "producer", "consumer", "ingress", "application", "node", "edge", "build"}
CAPTURED = {"F01", "F02", "F03", "F05", "F09", "F13"}
LIVE_EXTENDED = {"F11", "F12", "F16"}


def raw_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def from_capture(raw):
    value = captured_values(raw)
    return {
        "request": {"app_match": value["actual_app_matches"]},
        "ws": {"received": value["delivered"], "handshake": True,
               "registry_error": value["consumer_registry_error"]},
        "rules": {"has_target": value["target_in_rules"], "http": value["rule_http_status"]},
        "deployed": {"has_target": value["target_in_deployed"]},
        "source": {k: value[k] for k in ("trigger_expected", "attempts", "accepted")},
        "registry": {"http": value["registry_http_status"]},
        "producer": {"running": value["producer_running"]},
    }


def historical_fields(run, app):
    directory = ROOT.parent / "delivery_semantics_pilot" / "captures" / run
    events = load(directory / "events.json")
    for item in events:
        if item.get("app_id") != app or item.get("phase") != "normal":
            continue
        frame = item.get("message") or item.get("frame") or item.get("data")
        if isinstance(frame, dict):
            frame = frame.get("data")
        if isinstance(frame, list):
            for entry in frame:
                if entry.get("device_name") == "d0" and isinstance(entry.get("device_msg"), dict):
                    return sorted(entry["device_msg"]), directory / "events.json"
    raise ValueError(f"missing field witness {run} {app}")


def synthetic(family, fault):
    values = {
        "request": {"app_match": True},
        "ws": {"received": not fault, "handshake": True},
        "rules": {"has_target": True, "http": 200},
        "deployed": {"has_target": True},
        "source": {"trigger_expected": True, "attempts": 7, "accepted": 7},
        "registry": {"http": 200}, "producer": {"running": True},
        "consumer": {"available": True}, "application": {"display_missing": False},
        "node": {"ready": True}, "edge": {"forwarding": True},
        "build": {"id": "b2", "protocol": "p2"}, "release": {"id": "b2", "protocol": "p2"},
    }
    if not fault:
        return values
    changes = {
        "F06": {"source": {"trigger_expected": True, "attempts": 7, "endpoint": "broker-a"},
                "mapper": {"endpoint": "broker-b"}},
        "F07": {"broker": {"received_event": 71, "delivery_rejected": True},
                "mapper": {"received_event": None}},
        "F08": {"mapper": {"forward_attempt": 71}, "dmi": {"rejected_event": 71}},
        "F10": {"producer": {"running": True, "published_event": 71},
                "consumer": {"available": True, "subscription_error_event": 71}},
        "F11": {"ws": {"received": False, "handshake": False},
                "ingress": {"requested_route": "/stream-old", "expected_route": "/stream",
                            "expected_route_works": True}},
        "F12": {"ws": {"received": True, "handshake": True, "sample": 71},
                "application": {"display_missing": True, "sample": 71, "mapping_error": True}},
        "F14": {"node": {"ready": False}, "edge": {"forwarding": False}},
        "F15": {"node": {"ready": True, "resource_event": "disk-pressure"},
                "consumer": {"available": False, "terminated": "evicted"}},
        "F16": {"ws": {"received": False, "handshake": False},
                "ingress": {"requested_route": "/stream", "expected_route": "/stream",
                            "expected_route_works": False},
                "consumer": {"available": False, "observed_exit": True}},
        "F17": {"ws": {"received": False, "handshake": True, "protocol_error": True},
                "build": {"id": "b1", "protocol": "p1"}},
    }
    values.update(changes[family])
    return values


def extended_capture(family, raw):
    value = from_capture(raw)
    value["ws"]["handshake"] = raw["ws_open"]
    value["ws"]["handshake_http"] = raw["http_status"]
    value["ingress"] = {"requested_route": raw["route"], "expected_route": raw["expected_route"],
                        "expected_route_works": (raw["expected_route_worked_before_intervention"]
                                                  and raw["consumer_running"])}
    value["consumer"] = {"available": raw["consumer_running"], "observed_exit": not raw["consumer_running"]}
    if family == "F12":
        app = raw["application"]
        assert app and app["sample"] in captured_values(raw)["sample_sequences"]
        value["ws"]["sample"] = app["sample"]
        value["application"] = {name: app[name] for name in ("sample", "mapping_error", "display_missing")}
    return value


def source_rows(family):
    if family in LIVE_EXTENDED and (path := ROOT / "captures" / f"{family}.json").exists():
        raw = load(path)
        fault, normal = [extended_capture(family, raw[k]) for k in ("fault", "control")]
        assert normal["ws"]["received"] and normal["ws"]["handshake"]
        if family == "F11":
            assert not fault["ws"]["handshake"] and fault["ws"]["handshake_http"] == 404
        if family == "F12":
            assert fault["ws"]["received"] and fault["application"]["mapping_error"]
            assert not normal["application"]["mapping_error"]
        if family == "F16":
            assert not fault["ws"]["handshake"] and fault["consumer"]["observed_exit"]
        return [fault, normal], "fresh_docker_extended", {str(path): raw_sha(path)}
    if family in CAPTURED:
        path = ROOT / "captures" / f"{family}.json"
        source = "fresh_docker"
        if not path.exists():
            path = E5 / "captures" / f"{family}-1.json"
            source = "historical_docker"
        raw = load(path)
        check_capture(family, captured_values(raw["fault"]), captured_values(raw["control"]))
        return [from_capture(raw[k]) for k in ("fault", "control")], source, {str(path): raw_sha(path)}
    if family == "F04":
        examples, sources = [], {}
        for run, app in (("run02", "a"), ("run03", "left")):
            fields, path = historical_fields(run, app)
            sources[str(path)] = raw_sha(path)
            harness = path.with_name("harness.go")
            sources[str(harness)] = raw_sha(harness)
            examples.append({"request": {"app_match": True},
                             "ws": {"received": True, "handshake": True, "fields": fields},
                             "contract": {"fields": ["sequence", "white"]}})
        assert examples[0]["ws"]["fields"] != examples[0]["contract"]["fields"]
        assert examples[1]["ws"]["fields"] == examples[1]["contract"]["fields"]
        return examples, "historical_field_with_static_contract", sources
    return [synthetic(family, fault) for fault in (True, False)], "synthetic_scenario", {}


def make_case(family, variant, values):
    case = id_for("case", "runbook-comparison-v1", family, variant)
    actual = "s1" if int(case[-1], 16) % 2 else "s2"
    other = "s2" if actual == "s1" else "s1"
    values = {k: dict(v) for k, v in values.items()}
    values["request"]["session"] = actual
    values["request"]["consumer"] = "c" + actual[-1]
    expected, missing = FAMILIES[family]
    if variant == "normal":
        expected = "NORMAL_IDLE" if family == "F05" else "DELIVERED"
    task = {"question": "应用报告指定设备的 event_tick 数据没有正常更新，请核对目标订阅以及可证实的异常。",
            "window": [0, 100], "scope": "target", "epoch": "current",
            "candidates": [{"session": s, "consumer": "c" + s[-1]} for s in ("s1", "s2")]}
    records = {}
    for tool in TOOLS:
        targets = (actual, other) if tool in BOUND else (None,)
        for target in targets:
            action = f"{tool}/{target}" if target else tool
            facts = values.get(tool)
            if target == other:
                facts = {"received": True, "handshake": True} if tool == "ws" else None
            records[action] = {"id": action, "scope": "target", "epoch": "current", "window": [0, 100],
                               "coverage": "complete" if facts is not None else "none",
                               "status": "ok" if facts is not None else "unavailable", "facts": facts or {}}
    gap = None
    if variant == "unknown":
        expected = "UNKNOWN"
        gap = f"{missing}/{actual}" if missing in BOUND else missing
        if family == "F05":
            records[gap]["coverage"] = "sample"
        else:
            records[gap].update(status="unavailable", coverage="none", facts={})
    return case, task, records, {"family": family, "variant": variant, "expected": expected,
                                  "target": None if gap == "request" else actual, "gap": gap}


def freeze():
    tasks, records, reference = {}, {}, {}
    for family in FAMILIES:
        pair, source, files = source_rows(family)
        for variant, values in zip(("fault", "normal", "unknown"), (*pair, pair[0])):
            case, task, observations, truth = make_case(family, variant, values)
            tasks[case], records[case] = task, observations
            reference[case] = {**truth, "source": source, "source_files": files}
    for name, value in (("tasks", tasks), ("observations", records), ("reference", reference)):
        dump(ROOT / "fixtures" / f"{name}.json", value)
    print(f"froze {len(tasks)} records across {len(FAMILIES)} fault families")


if __name__ == "__main__":
    freeze()
