"""Independent standard-library semantic checker; no gold/fault labels as inputs.

This is a feasibility reference implementation, not a claimed novel algorithm.
Only statically known rule/connection epochs are evaluated. No latency or
per-message delivery guarantee is inferred.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import time

PASS = "OBSERVED_PASS"
BAD = "CONTENT_VIOLATION"
UNKNOWN = "UNKNOWN"
ERROR = "LOCAL_ERROR"


def selected_fields(source: dict, patterns: list[str]) -> dict:
    """Independent regex specification: union of includes minus exclusions."""
    clean = list(dict.fromkeys(p.strip() for p in patterns if p.strip()))
    if any(any(c in p for c in "?[]") for p in clean):
        raise ValueError("only * wildcard is supported by frozen contract")
    include = [p for p in clean if not p.startswith("!")]
    exclude = [p[1:] for p in clean if p.startswith("!")]
    if not include:
        include = ["*"]
    def matches(key, pattern):
        return re.fullmatch(re.escape(pattern).replace(r"\*", ".*"), key, flags=re.DOTALL) is not None
    return {k: v for k, v in source.items()
            if any(matches(k, p) for p in include)
            and not any(matches(k, p) for p in exclude)}


def inspect(case: dict) -> dict:
    """case has only contract, source ledger, and public observed messages."""
    contract = case.get("contract")
    if not contract:
        return {"status": UNKNOWN, "evidence": ["no audited effective contract"]}
    device, topic = contract["device_name"], contract["device_topic"]
    mode = contract["data_mode"]
    source = [x for x in case["source_ledger"]
              if x["device_name"] == device and x["device_topic"] == topic]
    valid, errors, violations, insufficient = 0, [], [], []
    for index, message in enumerate(case["observations"]):
        if message.get("error"):
            errors.append({"observation": index, "reason": message["error"]})
            continue
        if message.get("app_id") != contract["app_id"]:
            violations.append({"observation": index, "reason": "wrong snapshot app_id"})
            continue
        items = message.get("data")
        if not isinstance(items, list):
            violations.append({"observation": index, "reason": "snapshot data is not list"})
            continue
        for item in items:
            key = item.get("device_name"), item.get("device_topic")
            if list(key) not in contract["session_targets"]:
                violations.append({"observation": index, "reason": "unsubscribed target", "item": item})
                continue
            if key != (device, topic):
                continue  # another independently scored target in the same snapshot
            if item.get("device_status") == "missing":
                insufficient.append("target has no sample yet")
                continue
            if item.get("device_status") == "error":
                errors.append({"observation": index, "reason": "explicit target error"})
                continue
            if item.get("device_status") != "ok":
                violations.append({"observation": index, "reason": "invalid status"})
                continue
            actual = {k: item[k] for k in ("device_msg", "device_raw") if k in item}
            expected = []
            for sample in source:
                if sample.get("send_started", float("-inf")) > message.get("_observed_elapsed", float("inf")):
                    continue
                value = {}
                if mode != "raw":
                    value["device_msg"] = selected_fields(sample["parsed"], contract["device_fields"])
                if mode != "filtered":
                    value["device_raw"] = sample["raw"]
                expected.append(value)
            if item.get("data_mode") != mode:
                violations.append({"observation": index, "reason": "wrong mode", "item": item})
            elif not expected:
                insufficient.append("source identity/content ledger unavailable")
            elif actual not in expected:
                violations.append({"observation": index, "reason": "content not allowed by source and effective rule", "actual": actual})
            else:
                valid += 1
    if violations:
        status = BAD
        evidence = violations
    elif errors:
        status = ERROR
        evidence = errors
    elif valid:
        status = PASS
        evidence = [f"{valid} observed target items satisfy this static content contract"]
    else:
        status = UNKNOWN
        evidence = insufficient or ["no qualifying target sample in observation window"]
    return {"status": status, "valid_items": valid, "violations": len(violations),
            "local_errors": len(errors), "evidence": evidence[:5],
            "scope": "observed static identity/mode/field/content only; no temporal delivery claim"}


def live_cases(capture: Path) -> list[dict]:
    events = json.loads((capture / "events.json").read_text())
    source = json.loads((capture / "source_ledger.json").read_text())
    # Freeze known per-connection contracts from experiment configuration, not gold.
    # cf-epoch0 remains filtered; Producer's new combined payload is decoded through
    # the old target mode. Configuration transition is separately reported.
    opened = [e for e in events if e["kind"] == "opened"]
    boundaries = [e for e in events if e["kind"] == "phase_started"]
    if boundaries:
        phase_ends = {row["phase"]: boundaries[i+1]["elapsed"] if i+1 < len(boundaries) else float("inf")
                      for i, row in enumerate(boundaries)}
        phases = [row["phase"] for row in boundaries]
    else:
        # Legacy capture before boundary instrumentation: frozen harness order.
        # Do not fabricate pre-opening cases for later-created sessions.
        phases = ["connected_idle", "normal", "silent", "merge", "config_transition", "old_connection", "reconnected", "registry503", "recovery"]
        phase_ends = None
    cases = []
    for opening in opened:
        app, session = opening["app_id"], opening["session"]
        session_end = min((e["elapsed"] for e in events if e["kind"] == "read_end" and e["session"] == session), default=float("inf"))
        targets = [["d0", "event_tick"]]
        if app == "nf":
            targets.append(["d1", "event_tick"])
        for phase in phases:
            if phase in ("config_transition", "setup", "cleanup"):
                continue
            if phase_ends is not None:
                if phase_ends[phase] <= opening["elapsed"]:
                    continue
                phase_start = next(row["elapsed"] for row in boundaries if row["phase"] == phase)
                if phase_start >= session_end:
                    continue
            elif phases.index(phase) < phases.index(opening["phase"]):
                continue
            for device, topic in targets:
                contract = {"app_id": app, "device_name": device,
                            "device_topic": topic, "session_targets": targets,
                            "data_mode": opening["mode_at_open"],
                            "device_fields": opening.get("fields_at_open", ["sequence", "black" if app == "ab" else "white"])}
                if opening["mode_at_open"] == "raw":
                    contract["device_fields"] = []
                if session == "cf-epoch1":
                    # Control-plane desired mode is not a verified effective
                    # cached Consumer version. Retain uncertainty explicitly.
                    contract = None
                observed = [dict(e["message"], _observed_elapsed=e["elapsed"]) for e in events if e["kind"] == "snapshot"
                            and e["session"] == session and e["phase"] == phase]
                cases.append({"id": f"{session}/{phase}/{device}", "provenance": "real_isolated_capture",
                              "contract": contract, "source_ledger": source, "observations": observed})
    return cases


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    cases = live_cases(args.capture) if args.capture else json.loads(args.cases.read_text())
    started = time.perf_counter()
    from reference_rules import inspect as reference
    rows = []
    for case in cases:
        # The checkers do not receive id, provenance, scenario labels, or gold.
        visible = {k: case[k] for k in ("contract", "source_ledger", "observations")}
        rows.append({"id": case["id"], "provenance": case["provenance"],
                     "checker": inspect(visible), "strong_rule_baseline": reference(visible)})
    duration = time.perf_counter() - started
    summary = {"units": len(rows), "unit": "target/connection/observation-window; correlated within one run",
               "elapsed_seconds": duration, "algorithm_superiority_claim": False,
               "counts": {s: sum(r["checker"]["status"] == s for r in rows)
                          for s in (PASS, BAD, UNKNOWN, ERROR)},
               "baseline_agreement": sum(r["checker"]["status"] == r["strong_rule_baseline"]["status"] for r in rows),
               "results": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    if args.capture:
        (args.output.parent / (args.output.stem + "_public_cases.json")).write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
