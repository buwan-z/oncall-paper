"""Score independent operational references, raw cited evidence and actual tool trajectories."""
from __future__ import annotations

import argparse
import random
from collections import defaultdict
from statistics import mean, median
from common import ROOT, action_catalog, dump, key, load


def valid_record(task, record, full=False):
    start, end = task["window"]
    left, right = record["window"]
    valid = (record["status"] == "ok" and record["scope"] == task["scope"]
             and record["epoch"] == task["epoch"] and left < end and right > start)
    return valid and (not full or (record["coverage"] == "complete" and left <= start and right >= end))


def validate_proof(task, expected, result):
    label = result["label"]
    actual = expected["actual"]
    direct = {call["action"]: call["record"] for call in result["calls"] if call["leaf"]}
    request_action = key("request", task["client"])
    if label == "UNKNOWN":
        gap = expected["gap"]
        if gap is None or result["stop"] == "budget" or gap not in result["gaps"] or gap not in direct:
            return False
        bound = result["session"] is None if gap == request_action else result["session"] == actual["session"]
        return bound and not valid_record(task, direct[gap], full=True)

    if result["session"] != actual["session"]:
        return False
    refs = set(result["evidence"])
    retrieved = {raw["id"]: raw for raw in direct.values()}
    if not refs or not refs <= retrieved.keys() or not all(valid_record(task, retrieved[ref]) for ref in refs):
        return False

    def fact(tool, subject, full=False):
        row = direct.get(key(tool, subject))
        if not row or row["id"] not in refs or not valid_record(task, row, full):
            return {}
        return row["values"]

    app, device = task["application"], task["device"]
    request = fact("request", task["client"])
    if request.get("session") != actual["session"] or request.get("consumer") != actual["consumer"]:
        return False
    if label == "WRONG_APP":
        return bool(request.get("actual_app") and request["actual_app"] != app
                    and fact("ws", actual["session"], True).get("delivered") is False)
    if request.get("actual_app") != app:
        return False
    if label == "DELIVERED":
        return fact("ws", actual["session"]).get("delivered") is True
    ws = fact("ws", actual["session"], True)
    if ws.get("delivered") is not False:
        return False
    if label in ("RULE_MISSING", "RULE_NOT_LOADED"):
        runtime = fact("rules", app, True)
        return (runtime.get("http_status") == 200 and runtime.get("has_target") is False
                and fact("deployed", app, True).get("has_target") is (label == "RULE_NOT_LOADED"))
    if label == "REGISTRY_FAILURE":
        return ws.get("consumer_registry_error") is True and fact("registry", device).get("http_status") == 503
    if label == "BUILD_MISMATCH":
        build = fact("build", actual["consumer"])
        release = fact("release", app)
        return bool(ws.get("protocol_rejection") and build.get("build") and release.get("approved_build")
                    and build["build"] != release["approved_build"] and build.get("protocol")
                    and release.get("protocol") and build["protocol"] != release["protocol"])
    if label == "NORMAL_IDLE":
        source = fact("source", device, True)
        return source.get("trigger_expected") is False and source.get("attempts") == 0
    if fact("rules", app).get("has_target") is not True:
        return False
    source = fact("source", device, True)
    if label == "SOURCE_IDLE":
        return source.get("trigger_expected") is True and source.get("attempts") == 0
    if label == "PRODUCER_DOWN":
        return (source.get("attempts", 0) > 0 and source.get("accepted") == 0
                and fact("producer", actual["producer"]).get("running") is False)
    if label == "BROKER_MISMATCH":
        broker = fact("broker", device).get("endpoint")
        mapper = fact("mapper", actual["mapper"]).get("endpoint")
        return bool(source.get("attempts", 0) > 0 and broker and mapper and broker != mapper)
    return False


def wrong_queries(task, answer):
    catalog = action_catalog(task)
    roles = {"ws": "session", "producer": "producer", "mapper": "mapper", "build": "consumer"}
    bound = None
    wrong = 0
    for call in answer["calls"]:
        action, record = call["action"], call["record"]
        if not call["leaf"]:
            continue
        move = catalog[action]
        if move["tool"] in roles:
            role = roles[move["tool"]]
            candidates = [p for p in task["graph"]["paths"] if p[role] == move["subject"]]
            start, end = task["window"]
            legal = any(p["scope"] == task["scope"] and p["window"][0] < end and p["window"][1] > start
                        and (bound is None or p["session"] == bound) for p in candidates)
            wrong += not legal
        if move["tool"] == "request" and valid_record(task, record):
            bound = record["values"].get("session")
    return wrong


def score(task, ref, result):
    label_match = result["label"] == ref["label"]
    proof = label_match and validate_proof(task, ref, result)
    if result["queries"] != sum(call["leaf"] for call in result["calls"]):
        raise ValueError("query count inconsistent with trace")
    normal_alarm = (ref["variant"] == "normal" and
                    result["label"] not in ("UNKNOWN", "INVALID", "DELIVERED", "NORMAL_IDLE"))
    return {
        "label_match": label_match, "correct": proof,
        "wrong_queries": wrong_queries(task, result), "queries": result["queries"],
        "normal": ref["variant"] == "normal", "false_alarm": normal_alarm,
        "fault": ref["variant"] == "fault", "unknown_expected": ref["variant"] == "unknown",
        "wrong_certainty": result["label"] not in ("UNKNOWN", "INVALID") and not proof,
        "budget_exhausted": result["stop"] == "budget", "invalid": result["label"] == "INVALID",
        "model_attempts": result.get("model_attempts", 0), "usage_records": result.get("usage_records", 0),
        "total_tokens_known": result.get("total_tokens_known", 0),
    }


def stats(rows):
    count = lambda name: sum(row[name] for row in rows)
    return {"n": len(rows), "correct": count("correct"), "label_match": count("label_match"),
            "queries": count("queries"), "wrong_queries": count("wrong_queries"),
            "normal_n": count("normal"), "normal_false_alarm": count("false_alarm"),
            "normal_correct": sum(r["normal"] and r["correct"] for r in rows),
            "fault_n": count("fault"), "fault_correct": sum(r["fault"] and r["correct"] for r in rows),
            "unknown_n": count("unknown_expected"),
            "unknown_correct": sum(r["unknown_expected"] and r["correct"] for r in rows),
            "wrong_certainty": count("wrong_certainty"), "budget_exhausted": count("budget_exhausted"),
            "invalid": count("invalid"), "model_attempts": count("model_attempts"),
            "usage_records": count("usage_records"), "total_tokens_known": count("total_tokens_known")}


def grouped_interval(pairs, statistic):
    groups = defaultdict(list)
    for group, before, after in pairs:
        groups[group].append((before, after))
    blocks = list(groups.values())
    if len(blocks) < 2:
        return None
    rng = random.Random(3817)
    values = []
    for _ in range(2000):
        sample = [item for block in rng.choices(blocks, k=len(blocks)) for item in block]
        value = statistic(sample)
        if value is not None:
            values.append(value)
    if len(values) < 1000:
        return None
    values.sort()
    return [values[int((len(values)-1)*p)] for p in (.025, .975)]


def paired_results(index, baseline):
    answer = {}
    for budget, method in sorted({(budget, method) for _, budget, method in index if method != baseline}):
        pairs = []
        for (case, cap, name), after in index.items():
            if (cap, name) == (budget, method) and (case, cap, baseline) in index:
                pairs.append((after["group"], index[case, cap, baseline], after))
        if not pairs:
            continue
        both = [(a, b) for _, a, b in pairs if a["correct"] and b["correct"]]
        delta_q = lambda rows: mean([b["queries"]-a["queries"] for a,b in rows if a["correct"] and b["correct"]]) if any(
            a["correct"] and b["correct"] for a,b in rows) else None
        delta_p = lambda rows: mean(int(b["correct"])-int(a["correct"]) for a,b in rows)
        differences = [b["queries"]-a["queries"] for a,b in both]
        answer[f"{method}@{budget}"] = {
            "n": len(pairs), "groups": len({group for group,_,_ in pairs}),
            "accuracy_delta": delta_p([(a,b) for _,a,b in pairs]),
            "accuracy_delta_cluster_interval": grouped_interval(pairs, delta_p),
            "joint_success_n": len(both),
            "joint_success_queries": [sum(a["queries"] for a,b in both), sum(b["queries"] for a,b in both)],
            "joint_success_median_delta": median(differences) if differences else None,
            "joint_success_mean_delta_cluster_interval": grouped_interval(pairs, delta_q),
            "all_queries": [sum(a["queries"] for _,a,b in pairs), sum(b["queries"] for _,a,b in pairs)],
            "after_fewer_same_success": sum(d < 0 for d in differences),
            "after_more_same_success": sum(d > 0 for d in differences),
        }
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=type(ROOT), default=ROOT / "results" / "runs.json")
    parser.add_argument("--fixtures", type=type(ROOT), default=ROOT / "fixtures")
    parser.add_argument("--output", type=type(ROOT), default=ROOT / "results" / "score.json")
    args = parser.parse_args()
    tasks = load(args.fixtures / "tasks.json")
    refs = load(args.fixtures / "reference.json")
    corpus = load(args.fixtures / "observations.json")
    runs = load(args.runs)
    group_scores = defaultdict(list)
    index = {}
    details = []
    for row in runs["rows"]:
        case, budget, result = row["case"], row["budget"], row["result"]
        label = refs[case]
        if label["split"] != runs["split"]:
            raise ValueError("split leakage")
        if result["queries"] > budget or any(corpus[case].get(call["action"]) != call["record"] for call in result["calls"]):
            raise ValueError("unrecorded or over-budget observation")
        method = result["method"]
        grade = score(tasks[case], label, result)
        detail = {"case": case, "method": method, "budget": budget, "family": label["family"],
                  "group": label["group"], "source_kind": label["source_kind"], **grade}
        index[case, budget, method] = detail
        details.append(detail)
        for dimension in ("overall", label["source_kind"], label["family"]):
            group_scores[f"{dimension}/{method}@{budget}"].append(detail)
    metrics = {k: stats(v) for k, v in group_scores.items()}
    minimum = {}
    for method in sorted({row["method"] for row in details}):
        points = [(budget, metrics[f"overall/{method}@{budget}"])
                  for budget in sorted({row["budget"] for row in details if row["method"] == method})]
        minimum[method] = {str(rate): next((budget for budget, values in points
                                           if values["correct"] / values["n"] >= rate), None)
                           for rate in (.8, .9, .95)}
    baseline = "strong_rule" if runs["mode"] == "deterministic_replay" else "strong_rule_llm"
    dump(args.output, {"split": runs["split"], "mode": runs["mode"], "metrics": metrics,
                       "minimum_tested_budget_at_accuracy": minimum,
                       "pairs_vs_rule": paired_results(index, baseline), "details": details})
    print(f"independently scored {len(details)} trajectories")


if __name__ == "__main__":
    main()
