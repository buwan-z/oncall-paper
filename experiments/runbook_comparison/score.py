"""Score frozen operational references and cited records, separately from policy."""
import argparse
from collections import defaultdict
from statistics import mean

from cases import BOUND, ROOT, dump, load

# Human-authored indispensable observations for each accepted diagnosis. Row
# values and their provenance are frozen with the fault intervention and control.
REQUIRED = {
    "RULE_MISSING": ("ws", "rules", "deployed"),
    "WRONG_APP": ("ws",),
    "RULE_NOT_LOADED": ("ws", "rules", "deployed"),
    "FIELD_MISMATCH": ("ws", "contract"),
    "SOURCE_IDLE": ("ws", "rules", "source"),
    "NORMAL_IDLE": ("ws", "source"),
    "BROKER_MISMATCH": ("ws", "rules", "source", "mapper"),
    "BROKER_MAPPER_REJECT": ("ws", "broker"),
    "DMI_REJECT": ("ws", "mapper", "dmi"),
    "REGISTRY_FAILURE": ("ws", "registry"),
    "PRODUCER_CONSUMER_LINK": ("ws", "producer", "consumer"),
    "WS_ROUTE_ERROR": ("ws", "ingress"),
    "APPLICATION_DISPLAY": ("ws", "application"),
    "PRODUCER_DOWN": ("ws", "rules", "source", "producer"),
    "NODE_EDGE_DOWN": ("ws", "node", "edge"),
    "RESOURCE_EVICTION": ("ws", "consumer", "node"),
    "CONSUMER_DOWN": ("ws", "consumer"),
    "BUILD_MISMATCH": ("ws", "build", "release"),
    "DELIVERED": ("ws",),
}


def eligible(task, record, full=False):
    start, end = task["window"]
    lower, upper = record["window"]
    return (record["status"] == "ok" and record["scope"] == task["scope"]
            and record["epoch"] == task["epoch"] and lower < end and upper > start
            and (not full or (record["coverage"] == "complete" and lower <= start and upper >= end)))


def required_keys(truth):
    return {"request"} | {f"{tool}/{truth['target']}" if tool in BOUND else tool
                          for tool in REQUIRED[truth["expected"]]}


def grade(task, store, truth, row):
    result = row["result"]
    trace = result["trace"]
    if len(set(trace)) != result["queries"] or len(trace) > row["budget"] or not set(trace) <= store.keys():
        raise ValueError(f"invalid trace: {row['case']}/{row['method']}")
    cited = set(result["evidence"])
    exact = result["label"] == truth["expected"] and result["session"] == truth["target"]
    if truth["expected"] == "UNKNOWN":
        gap = truth["gap"]
        supported = (exact and result["stop"] != "budget" and gap in result["gaps"]
                     and gap in trace and not eligible(task, store[gap], full=True))
    else:
        need = required_keys(truth)
        target = truth["target"]
        supported = (exact and need <= cited <= set(trace) and
                     all(eligible(task, store[key]) and ("/" not in key or key.endswith("/" + target))
                         for key in cited) and
                     all(eligible(task, store[key], full=True) for key in need
                         if key.split("/")[0] == "ws" and store[key]["facts"].get("received") is False
                         or key in ("rules", "deployed") and store[key]["facts"].get("has_target") is False
                         or key == "source" and any(store[key]["facts"].get(f) == 0
                                                    for f in ("attempts", "accepted"))))
    bound = None
    wrong = 0
    for key in trace:
        if key == "request" and eligible(task, store[key]):
            bound = store[key]["facts"]["session"]
        if bound and "/" in key and key.split("/")[1] != bound:
            wrong += 1
    known = [attempt for attempt in row["requests"]
             if isinstance(attempt.get("prompt_tokens"), int) and isinstance(attempt.get("completion_tokens"), int)]
    return {**{k: row[k] for k in ("case", "method", "budget")}, **truth,
            "label": result["label"], "label_match": result["label"] == truth["expected"],
            "correct": supported, "target_correct": result["session"] == truth["target"],
            "unsupported_decision": result["label"] not in ("UNKNOWN", "INVALID", "DEFERRED") and not supported,
            "false_alarm": truth["variant"] == "normal" and result["label"] not in {
                "UNKNOWN", "INVALID", "DEFERRED", "DELIVERED", "NORMAL_IDLE"},
            "invalid": result["label"] == "INVALID", "stop": result["stop"],
            "queries": result["queries"], "wrong_queries": wrong, "requests": len(row["requests"]),
            "request_errors": sum(a["error"] is not None for a in row["requests"]),
            "prompt_tokens": sum(a["prompt_tokens"] for a in known),
            "completion_tokens": sum(a["completion_tokens"] for a in known),
            "missing_usage": len(row["requests"]) - len(known),
            "model_seconds": sum(a["seconds"] for a in row["requests"])}


def stats(rows):
    fields = ("correct", "label_match", "target_correct", "queries", "wrong_queries", "unsupported_decision",
              "false_alarm", "invalid", "requests", "request_errors", "prompt_tokens", "completion_tokens",
              "missing_usage", "model_seconds")
    return {**{key: sum(r[key] for r in rows) for key in fields}, "n": len(rows)}


def compare(groups):
    pairs = {}
    for (budget, method), items in groups.items():
        baseline = groups.get((budget, "strong_rule"), [])
        if method == "strong_rule" or not baseline:
            continue
        ref = {r["case"]: r for r in baseline}
        paired = [(ref[row["case"]], row) for row in items if row["case"] in ref]
        overlap = [(a, b) for a, b in paired if a["correct"] and b["correct"]]
        pairs[f"{method}@{budget}"] = {
            "n": len(paired), "jointly_correct": len(overlap),
            "baseline_correct": sum(a["correct"] for a, b in paired),
            "candidate_correct": sum(b["correct"] for a, b in paired),
            "baseline_queries_joint_success": sum(a["queries"] for a, b in overlap),
            "candidate_queries_joint_success": sum(b["queries"] for a, b in overlap),
            "mean_delta_joint": mean(b["queries"] - a["queries"] for a, b in overlap) if overlap else None,
            "fewer_more_joint": [sum(b["queries"] < a["queries"] for a, b in overlap),
                                 sum(b["queries"] > a["queries"] for a, b in overlap)],
        }
    return pairs


def main(args):
    tasks, observations, refs = [load(args.fixtures / f"{name}.json")
                                  for name in ("tasks", "observations", "reference")]
    by_method, by_source, by_condition = defaultdict(list), defaultdict(list), defaultdict(list)
    details = []
    for file in args.runs:
        for row in load(file):
            case = row["case"]
            result = grade(tasks[case], observations[case], refs[case], row)
            details.append(result)
            suffix = f"{row['method']}@{row['budget']}"
            by_method[row["budget"], row["method"]].append(result)
            by_source[f"{result['source']}/{suffix}"].append(result)
            by_condition[f"{result['variant']}/{suffix}"].append(result)
    dump(args.output, {"overall": {f"{method}@{budget}": stats(rows)
                                   for (budget, method), rows in by_method.items()},
                       "source": {name: stats(rows) for name, rows in by_source.items()},
                       "variant": {name: stats(rows) for name, rows in by_condition.items()},
                       "pairs": compare(by_method), "details": details})
    print(f"scored {len(details)} trajectories", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=type(ROOT), default=ROOT / "fixtures")
    parser.add_argument("--runs", nargs="+", required=True, type=type(ROOT))
    parser.add_argument("--output", required=True, type=type(ROOT))
    main(parser.parse_args())
