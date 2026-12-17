"""Strong imperative rule reference, same public contract and observations.

Independent implementation of content checks, including a non-regex * matcher.
This baseline is expected to tie the semantic checker in this pilot.
"""


def glob(text, pattern):
    # Dynamic programming full match, independent of analyze.py regex.
    if not pattern:
        return not text
    row = [True] + [False] * len(text)
    for token in pattern:
        new = [row[0] and token == "*"] + [False] * len(text)
        for i, char in enumerate(text, 1):
            new[i] = (row[i] or new[i - 1]) if token == "*" else (row[i - 1] and token == char)
        row = new
    return row[-1]


def inspect(case):
    c = case.get("contract")
    if not c:
        return {"status": "UNKNOWN"}
    patterns = list({x.strip() for x in c["device_fields"] if x.strip()})
    if any(any(ch in x for ch in "?[]") for x in patterns):
        raise ValueError("invalid wildcard")
    includes = [x for x in patterns if not x.startswith("!")] or ["*"]
    excludes = [x[1:] for x in patterns if x.startswith("!")]
    allowed = []
    for sample in case["source_ledger"]:
        if (sample["device_name"], sample["device_topic"]) != (c["device_name"], c["device_topic"]):
            continue
        value = {}
        if c["data_mode"] != "raw":
            fields = {}
            for k, v in sample["parsed"].items():
                if any(glob(k, x) for x in includes) and not any(glob(k, x) for x in excludes):
                    fields[k] = v
            value["device_msg"] = fields
        if c["data_mode"] != "filtered":
            value["device_raw"] = sample["raw"]
        allowed.append((sample.get("send_started", float("-inf")), value))
    seen, local, bad = False, False, False
    for message in case["observations"]:
        if message.get("error"):
            local = True
            continue
        if message.get("app_id") != c["app_id"] or not isinstance(message.get("data"), list):
            bad = True
            continue
        for item in message["data"]:
            key = [item.get("device_name"), item.get("device_topic")]
            if key not in c["session_targets"]:
                bad = True
                continue
            if key != [c["device_name"], c["device_topic"]]:
                continue
            state = item.get("device_status")
            if state == "missing":
                continue
            if state == "error":
                local = True
                continue
            if state != "ok" or item.get("data_mode") != c["data_mode"]:
                bad = True
                continue
            causal_allowed = [value for started, value in allowed if started <= message.get("_observed_elapsed", float("inf"))]
            if not causal_allowed:
                continue
            actual = {k: v for k, v in item.items() if k in ("device_msg", "device_raw")}
            if actual in causal_allowed:
                seen = True
            else:
                bad = True
    return {"status": "CONTENT_VIOLATION" if bad else "LOCAL_ERROR" if local else "OBSERVED_PASS" if seen else "UNKNOWN"}
