"""Freeze hand-auditable SYNTHETIC checker boundary cases and separate gold.

No subject-system model or automatic method creates these observations.
Fields and expected outputs below are written explicitly for manual review.
This is NOT a generated-test discovery benchmark.
"""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source = [{"device_name": "d0", "device_topic": "event_tick",
           "parsed": {"sequence": n, "white": 10*n, "black": 100*n},
           "raw": {"sequence": n, "raw_value": "d0"}, "rpc_ok": True}
          for n in (1, 2, 3)]


def contract(mode="filtered", fields=None):
    return {"app_id": "clean", "device_name": "d0", "device_topic": "event_tick",
            "session_targets": [["d0", "event_tick"]], "data_mode": mode,
            "device_fields": fields if fields is not None else ([] if mode == "raw" else ["sequence", "white"])}


def item(mode="filtered", n=1):
    result = {"device_name": "d0", "device_topic": "event_tick", "device_status": "ok", "data_mode": mode}
    if mode != "raw": result["device_msg"] = {"sequence": n, "white": n*10}
    if mode != "filtered": result["device_raw"] = {"sequence": n, "raw_value": "d0"}
    return result


cases, gold = [], []


def add(cid, c, items, expected, reason, ledger=None):
    obs = [{"app_id": "clean", "data": [i]} for i in items]
    cases.append({"id": cid, "provenance": "synthetic_handwritten_fixture",
                  "contract": c, "source_ledger": copy.deepcopy(source if ledger is None else ledger), "observations": obs})
    gold.append({"id": cid, "expected": expected, "manual_rationale": reason})


add("q01", contract(), [item()], "OBSERVED_PASS", "exact selected fields; scoped static content only")
add("q02", contract("raw"), [item("raw")], "OBSERVED_PASS", "raw contains source raw only")
add("q03", contract("filtered+raw"), [item("filtered+raw")], "OBSERVED_PASS", "combined matching fields and raw")
add("q04", contract(fields=["!black"]), [item()], "OBSERVED_PASS", "exclusion-only means all minus black")
add("q05", contract(fields=["*", "!bl*"]), [item()], "OBSERVED_PASS", "include union followed by exclusions")
missing = {"device_name": "d0", "device_topic": "event_tick", "device_status": "missing", "data_mode": "filtered"}
add("q06", contract(), [missing], "UNKNOWN", "missing is not device offline or delivery violation")
add("q07", contract(), [], "UNKNOWN", "silence/finite observation cannot prove failure")
add("q08", contract(), [item(n=3)], "OBSERVED_PASS", "intermediate values may be coalesced; no per-message claim")
add("q09", contract(), [item(n=3), item(n=1)], "OBSERVED_PASS", "sequence is payload; no max-sequence/latest-generation rule asserted")
error = dict(missing, device_status="error")
add("q10", contract(), [error], "LOCAL_ERROR", "explicit target error is local, not exact code root cause")
polluted = item(); polluted["device_msg"]["black"] = 100
add("q11", contract(), [polluted], "CONTENT_VIOLATION", "unselected black field in observed payload")
identity = item(); identity["device_name"] = "other"
add("q12", contract(), [identity], "CONTENT_VIOLATION", "observed unsubscribed target identity")
mode = item(); mode["data_mode"] = "raw"
add("q13", contract(), [mode], "CONTENT_VIOLATION", "known static contract disagrees with declared mode")
add("q14", None, [item()], "UNKNOWN", "effective rule is unavailable")
raw_extra = item(); raw_extra["device_raw"] = {"sequence": 1, "raw_value": "d0"}
add("q15", contract(), [raw_extra], "CONTENT_VIOLATION", "filtered observation contains unrequested raw component")
add("q16", contract(), [item()], "UNKNOWN", "input content reference unavailable", ledger=[])
add("q17", contract(), [item()], "UNKNOWN", "future send cannot explain an earlier observation", ledger=[dict(source[0], send_started=10)])
cases[-1]["observations"][0]["_observed_elapsed"] = 5
newline_source = copy.deepcopy(source[0]); newline_source["parsed"]["line\nkey"] = 123
newline_item = item(); newline_item["device_msg"]["line\nkey"] = 123
add("q18", contract(fields=["*", "!black"]), [newline_item], "OBSERVED_PASS", "* also matches newline inside JSON key", ledger=[newline_source])
(ROOT / "fixtures").mkdir(exist_ok=True)
(ROOT / "fixtures" / "public_cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2)+"\n")
(ROOT / "fixtures" / "gold.json").write_text(json.dumps(gold, ensure_ascii=False, indent=2)+"\n")
print(f"frozen {len(cases)} synthetic cases; gold is separate and never passed to checker")
