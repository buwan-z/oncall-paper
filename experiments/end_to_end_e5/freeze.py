"""Freeze captured facts, artificial candidates and references before running planners."""
from __future__ import annotations

import argparse
import hashlib
from common import ROOT, action_catalog, digest, dump, id_for, key, load

FAMILIES = ("F01", "F02", "F03", "F05", "F06", "F09", "F13", "F17")
LABELS = dict(zip(FAMILIES, ("RULE_MISSING", "WRONG_APP", "RULE_NOT_LOADED", "SOURCE_IDLE",
                             "BROKER_MISMATCH", "REGISTRY_FAILURE", "PRODUCER_DOWN", "BUILD_MISMATCH")))
MODEL_SAMPLE = (
    ("F01", 1, "fault"), ("F03", 2, "fault"), ("F06", 1, "fault"), ("F13", 2, "fault"),
    ("F02", 2, "normal"), ("F05", 1, "normal"), ("F09", 2, "normal"), ("F17", 1, "normal"),
    ("F01", 2, "unknown"), ("F05", 2, "unknown"), ("F09", 1, "unknown"), ("F17", 2, "unknown"),
)
GAPS = dict(zip(FAMILIES, ("deployed", "request", "deployed", "source",
                           "mapper", "registry", "producer", "release")))


def captured_values(raw):
    start, end = raw["window"]
    frames = [entry for entry in raw["frames"] if "frame" in entry and entry["t"] < end]
    frame_rows = [entry["frame"] for entry in frames if start <= entry["t"]]
    sends = [row for row in raw["source_attempts"]
             if start <= row["t"] < end and row["device"] == raw["device"]]
    delivered = [item["device_msg"]["sequence"] for row in frame_rows for item in row.get("data", [])
                 if item["device_name"] == raw["device"] and item["device_topic"] == raw["topic"]
                 and item["device_status"] == "ok" and isinstance(item.get("device_msg"), dict)
                 and item["device_msg"]["sequence"] in {send["sequence"] for send in sends}]
    error_frames = [entry for entry in frames if any("error" in field.lower() for field in entry["frame"])]
    runtime = raw["runtime_query"]
    matching = lambda rules: any(r["device_name"] == raw["device"] and r["device_topic"] == raw["topic"]
                                for r in rules)
    registry_consumer_error = any("503" in str(value) and "consumer" in str(value)
                                  for entry in error_frames for value in entry["frame"].values())
    return {
        "window": raw["window"], "actual_app_matches": raw["app"] == raw["requested_app"],
        "delivered": bool(delivered), "sample_sequences": sorted(set(delivered)),
        "trigger_expected": raw["trigger_expected"], "attempts": len(sends),
        "accepted": sum(row["ok"] for row in sends),
        "target_in_deployed": matching(raw["deployed_fixture"]),
        "target_in_rules": matching(runtime["rows"]) if runtime["status"] == 200 else None,
        "rule_http_status": runtime["status"], "registry_http_status": raw["address_query"]["status"],
        "consumer_registry_error": registry_consumer_error,
        "session_error_times_ms": [entry["t"] for entry in error_frames],
        "producer_running": raw["producer_state"]["Running"],
    }


def synthetic_values(family, variant, layout):
    normal = variant == "normal"
    values = {
        "window": [1000, 2200], "actual_app_matches": True, "delivered": normal,
        "sample_sequences": [71 + layout] if normal else [],
        "trigger_expected": True, "attempts": 8, "accepted": 8 if normal or family == "F17" else 0,
        "target_in_deployed": True, "target_in_rules": True, "rule_http_status": 200,
        "registry_http_status": 200, "consumer_registry_error": False, "producer_running": True,
    }
    if family == "F06":
        values["source_broker"] = "broker-left"
        values["mapper_broker"] = "broker-left" if normal else "broker-right"
    else:
        # Healthy control retains a deployment deviation, with observed delivery.
        values["live_build"] = "artifact-a"
        values["approved_build"] = "artifact-b"
        values["required_protocol"] = "telemetry-v2"
        values["build_protocol"] = "telemetry-v1"
        values["protocol_rejection"] = not normal
    return values


def check_capture(family, fault, normal):
    assert normal["actual_app_matches"] and normal["producer_running"], (family, normal)
    if family == "F05":
        assert not normal["delivered"] and not normal["trigger_expected"] and normal["attempts"] == 0
    else:
        assert normal["delivered"], (family, normal)
    assert not fault["delivered"], (family, fault)
    if family == "F01":
        assert fault["target_in_rules"] is False and not fault["target_in_deployed"] and fault["accepted"] > 0
    if family == "F02":
        assert not fault["actual_app_matches"] and fault["accepted"] > 0
    if family == "F03":
        assert fault["target_in_rules"] is False and fault["target_in_deployed"] and fault["accepted"] > 0
    if family == "F05":
        assert fault["trigger_expected"] and fault["attempts"] == 0
    if family == "F09":
        assert fault["registry_http_status"] == 503 and fault["consumer_registry_error"], fault
    if family == "F13":
        assert not fault["producer_running"] and fault["attempts"] > 0 and not fault["accepted"]


def make_case(family, layout, variant, value, source_kind, source_ref):
    salt = (family, layout, variant, source_ref)
    task = {"scope": id_for("scope", *salt), "epoch": id_for("epoch", *salt),
            "window": value["window"], "application": id_for("app", *salt),
            "device": id_for("device", *salt), "client": id_for("client", *salt),
            "topic": "event_tick"}
    task["question"] = f"应用 {task['application']} 这个时间段看不到设备 {task['device']} 的 {task['topic']} 数据。请定位问题并给出依据。"
    paths = []
    for position in range((2, 1, 4)[layout]):
        path = {role: id_for(role, *salt, position)
                for role in ("session", "producer", "consumer", "mapper", "node")}
        path.update(scope=task["scope"], epoch=task["epoch"], window=task["window"])
        if position == 1:
            path["window"] = [0, task["window"][0]]
        if position == 3:
            path["scope"] = id_for("scope", *salt, "other")
        paths.append(path)
    actual = paths[0]
    task["graph"] = {"paths": sorted(paths, key=lambda row: row["session"])}
    records = {}

    def add(tool, subject, values, path=None, coverage="complete", status="ok"):
        if path is None:
            path = task
        action = key(tool, subject)
        records[action] = {"id": id_for("ev", *salt, action), "tool": tool, "subject": subject,
                           "scope": path["scope"], "epoch": path["epoch"], "window": path["window"],
                           "coverage": coverage, "status": status, "values": values}

    actual_app = task["application"] if value["actual_app_matches"] else id_for("app", *salt, "other")
    add("request", task["client"], {"actual_app": actual_app, "session": actual["session"],
                                   "consumer": actual["consumer"]})
    add("rules", task["application"], {"has_target": value["target_in_rules"],
                                      "http_status": value["rule_http_status"]})
    add("deployed", task["application"], {"has_target": value["target_in_deployed"]})
    add("source", task["device"], {name: value[name] for name in ("trigger_expected", "attempts", "accepted")})
    add("registry", task["device"], {"http_status": value["registry_http_status"]})
    add("broker", task["device"], {"endpoint": value["source_broker"]} if "source_broker" in value else {},
        status="ok" if "source_broker" in value else "unavailable")
    add("release", task["application"], {"approved_build": value["approved_build"],
                                        "protocol": value["required_protocol"]} if "approved_build" in value else {},
        status="ok" if "approved_build" in value else "unavailable")
    for path in paths:
        target = path == actual
        add("ws", path["session"], {"delivered": value["delivered"] if target else True,
                                    "sample_sequences": value["sample_sequences"] if target else [42],
                                    "consumer_registry_error": target and value["consumer_registry_error"],
                                    "session_error_times_ms": value.get("session_error_times_ms", []) if target else [],
                                    "protocol_rejection": target and value.get("protocol_rejection", False)}, path)
        add("producer", path["producer"], {"running": value["producer_running"] if target else True}, path)
        add("mapper", path["mapper"], {"endpoint": value["mapper_broker"]} if "mapper_broker" in value else {},
            path, status="ok" if "mapper_broker" in value else "unavailable")
        add("build", path["consumer"], {"build": value["live_build"],
                                        "protocol": value["build_protocol"]} if "live_build" in value else {},
            path, status="ok" if "live_build" in value else "unavailable")

    expected = ("NORMAL_IDLE" if family == "F05" else "DELIVERED") if variant == "normal" else LABELS[family]
    gap = None
    if variant == "unknown":
        expected = "UNKNOWN"
        tool = GAPS[family]
        subjects = dict(request=task["client"], deployed=task["application"], source=task["device"],
                        mapper=actual["mapper"], registry=task["device"], producer=actual["producer"],
                        release=task["application"])
        gap = key(tool, subjects[tool])
        if family == "F05":
            records[gap].update(coverage="sample", values={"trigger_expected": True, "attempts": 0, "accepted": 0})
        else:
            records[gap].update(coverage="none", status="unavailable", values={})
    assert set(records) == set(action_catalog(task)), set(records) ^ set(action_catalog(task))
    return task, records, {"family": family, "variant": variant, "label": expected,
                           "actual": actual, "gap": gap, "source_kind": source_kind, "source_ref": source_ref}


def freeze(output):
    tasks, observations, reference, sources = {}, {}, {}, {}
    for family in FAMILIES:
        for layout in range(3):
            if family in ("F06", "F17"):
                fault, normal = (synthetic_values(family, v, layout) for v in ("fault", "normal"))
                ref = "fixture:" + digest([fault, normal])
                source = "synthetic"
            else:
                path = ROOT / "captures" / f"{family}-{layout}.json"
                capture = load(path)
                if capture["family"] != family or capture["layout"] != layout:
                    raise ValueError(f"capture metadata mismatch: {path}")
                fault, normal = (captured_values(capture[v]) for v in ("fault", "control"))
                check_capture(family, fault, normal)
                ref = hashlib.sha256(path.read_bytes()).hexdigest()
                sources[str(path.relative_to(ROOT))] = ref
                source = "captured" if layout == 1 else "captured_with_candidate_fixtures"
            group = id_for("group", family, layout)
            for variant in ("fault", "normal", "unknown"):
                ident = id_for("case", family, layout, variant)
                task, values, row = make_case(family, layout, variant, normal if variant == "normal" else fault,
                                             source, ref)
                tasks[ident], observations[ident] = task, values
                reference[ident] = dict(row, group=group, layout=layout,
                                        split="development" if layout == 0 else "test")
    for name, value in (("tasks.json", tasks), ("observations.json", observations), ("reference.json", reference),
                        ("index.json", {case: row["split"] for case, row in reference.items()})):
        dump(output / name, value)
    model_sample = [id_for("case", *sample) for sample in MODEL_SAMPLE]
    assert all(reference[case]["split"] == "test" for case in model_sample)
    dump(output / "model_sample.json", model_sample)
    dump(output / "manifest.json", {
        "artifacts": {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
                      for name in ("tasks.json", "observations.json", "reference.json", "index.json", "model_sample.json")},
        "captures": sources,
        "protocol": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                     for name in ("capture.go", "capture_matrix.py", "build_capture.sh", "common.py", "freeze.py",
                                  "planner.py", "run.py", "score.py", "model_run.py", "test_e5.py", "PROTOCOL.md")},
        "cases": len(tasks), "groups": len({row["group"] for row in reference.values()}),
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=type(ROOT), default=ROOT / "fixtures")
    args = parser.parse_args()
    freeze(args.output)
