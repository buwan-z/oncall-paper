"""Recheck actual model claims and locate avoidable queries in replay traces."""
import argparse
from collections import Counter, defaultdict

from cases import ROOT, dump, load
from policies import Replay, inspect
from score import grade, required_keys


def recheck(task, observations, row):
    replay = Replay(task, observations, row["budget"])
    for action in row["result"]["trace"]:
        replay.read(action)
    if "request" in replay.cache and (not replay.session or replay.action("ws") in replay.cache):
        result, _ = inspect(replay)
        return result
    return None


def checked_rows(tasks, observations, rows):
    outputs, decisions = [], []
    for row in rows:
        if row["method"] not in ("runbook_qwen", "raw_qwen_final", "compact_qwen_final"):
            continue
        case_id = row["case"]
        raw = row["result"]
        verified = recheck(tasks[case_id], observations[case_id], row)
        if verified is None:
            revised = {**raw, "label": "DEFERRED", "evidence": [], "gaps": [], "stop": "review_deferred"}
            disposition = "more_evidence_needed"
        elif raw["label"] == verified["label"]:
            revised = verified
            disposition = "verified_or_repaired_references"
        else:
            revised = verified
            disposition = "replaced_with_verified_result"
        outputs.append({**row, "method": row["method"] + "_checked", "result": revised})
        decisions.append({"case": case_id, "method": row["method"], "disposition": disposition,
                          "before": raw["label"], "after": revised["label"],
                          "refs_added": sorted(set(revised["evidence"]) - set(raw["evidence"])),
                          "refs_removed": sorted(set(raw["evidence"]) - set(revised["evidence"]))})
    return outputs, decisions


def gaps_analysis(tasks, observations, refs, offline):
    by_policy = defaultdict(list)
    for row in offline:
        case = row["case"]
        if row["budget"] != 12 or refs[case]["variant"] != "fault":
            continue
        result = grade(tasks[case], observations[case], refs[case], row)
        proof = required_keys(refs[case])
        trace = row["result"]["trace"]
        by_policy[row["method"]].append({"family": result["family"], "actual": len(trace),
                                        "certificate_query_lower_bound": len(proof),
                                        "queried_outside_certificate": [key for key in trace if key not in proof],
                                        "correct": result["correct"]})
    return {name: {"cases": rows,
                   "outside_proof_frequency": dict(Counter(key.split("/")[0] for row in rows if row["correct"]
                                                           for key in row["queried_outside_certificate"]))}
            for name, rows in by_policy.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=type(ROOT))
    parser.add_argument("--offline", type=type(ROOT), default=ROOT / "results" / "offline.json")
    parser.add_argument("--outdir", type=type(ROOT), default=ROOT / "results")
    args = parser.parse_args()
    tasks, observations, refs = [load(ROOT / "fixtures" / f"{name}.json")
                                  for name in ("tasks", "observations", "reference")]
    dump(args.outdir / "avoidable_query_analysis.json", gaps_analysis(tasks, observations, refs, load(args.offline)))
    if args.model:
        applied, decisions = checked_rows(tasks, observations, load(args.model))
        dump(args.outdir / "checked_qwen.json", applied)
        dump(args.outdir / "qwen_verification_decisions.json", decisions)


if __name__ == "__main__":
    main()
