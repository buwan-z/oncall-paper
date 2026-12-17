"""Same evidence semantics, with replaceable query ordering and model roles."""
from dataclasses import dataclass
from cases import BOUND, TOOLS

PRESENT = ("ws", "received", True)
ABSENT = ("ws", "received", False)
RULES = ("rules", "has_target", True)
FULL = {ABSENT, ("rules", "has_target", False), ("deployed", "has_target", False),
        ("source", "attempts", 0), ("source", "accepted", 0)}
# Compare operands inside the same scope after both tools have returned.
PROOFS = {
    "WRONG_APP": [("request", "app_match", False), ABSENT],
    "RULE_MISSING": [ABSENT, ("rules", "http", 200), ("rules", "has_target", False),
                     ("deployed", "has_target", False)],
    "RULE_NOT_LOADED": [ABSENT, ("rules", "http", 200), ("rules", "has_target", False),
                        ("deployed", "has_target", True)],
    "FIELD_MISMATCH": [PRESENT, ("ws", "fields", ("ne", "contract", "fields"))],
    "SOURCE_IDLE": [ABSENT, RULES, ("source", "trigger_expected", True), ("source", "attempts", 0)],
    "NORMAL_IDLE": [ABSENT, ("source", "trigger_expected", False), ("source", "attempts", 0)],
    "BROKER_MISMATCH": [ABSENT, RULES, ("source", "attempts", "positive"),
                        ("source", "endpoint", ("ne", "mapper", "endpoint"))],
    "BROKER_MAPPER_REJECT": [ABSENT, ("broker", "received_event", "present"),
                            ("broker", "delivery_rejected", True)],
    "DMI_REJECT": [ABSENT, ("mapper", "forward_attempt", ("eq", "dmi", "rejected_event"))],
    "REGISTRY_FAILURE": [ABSENT, ("ws", "registry_error", True), ("registry", "http", 503)],
    "PRODUCER_CONSUMER_LINK": [ABSENT, ("producer", "published_event",
                                      ("eq", "consumer", "subscription_error_event"))],
    "WS_ROUTE_ERROR": [ABSENT, ("ws", "handshake", False), ("ingress", "expected_route_works", True),
                       ("ingress", "requested_route", ("ne", "ingress", "expected_route"))],
    "APPLICATION_DISPLAY": [PRESENT, ("ws", "sample", ("eq", "application", "sample")),
                            ("application", "mapping_error", True), ("application", "display_missing", True)],
    "PRODUCER_DOWN": [ABSENT, RULES, ("source", "attempts", "positive"),
                      ("source", "accepted", 0), ("producer", "running", False)],
    "NODE_EDGE_DOWN": [ABSENT, ("node", "ready", False), ("edge", "forwarding", False)],
    "RESOURCE_EVICTION": [ABSENT, ("node", "resource_event", "disk-pressure"),
                          ("consumer", "terminated", "evicted"), ("consumer", "available", False)],
    "CONSUMER_DOWN": [ABSENT, ("ws", "handshake", False), ("consumer", "available", False),
                      ("consumer", "observed_exit", True)],
    "BUILD_MISMATCH": [ABSENT, ("ws", "protocol_error", True),
                       ("build", "id", ("ne", "release", "id")),
                       ("build", "protocol", ("ne", "release", "protocol"))],
}
ORDER = ("rules", "deployed", "source", "registry", "producer", "consumer", "broker", "mapper",
         "dmi", "ingress", "node", "edge", "build", "release", "contract", "application")


@dataclass
class Proof:
    evidence: set
    missing: set


class Replay:
    def __init__(self, task, records, budget):
        self.task, self._records, self.budget = task, records, budget
        self.cache = {}
        self.calls = []
        self.session = None
        self.wrong = 0

    @property
    def options(self):
        sessions = ("s1", "s2") if self.session is None else (self.session,)
        return sorted({f"{tool}/{s}" for tool in BOUND for s in sessions} | (set(TOOLS) - BOUND))

    def read(self, action):
        if action in self.cache:
            return self.cache[action]
        if action not in self._records or len(self.cache) >= self.budget:
            raise ValueError(f"invalid or over-budget query: {action}")
        if self.session and "/" in action:
            self.wrong += action.split("/")[1] != self.session
        row = self._records[action]
        self.cache[action] = row
        self.calls.append(action)
        if action == "request" and self.valid(row):
            self.session = row["facts"].get("session")
        return row

    def valid(self, row, full=False):
        if not row or row["status"] != "ok" or row["scope"] != self.task["scope"] or row["epoch"] != self.task["epoch"]:
            return False
        start, end = self.task["window"]
        left, right = row["window"]
        return left < end and right > start and (not full or
            (row["coverage"] == "complete" and left <= start and right >= end))

    def action(self, tool):
        return f"{tool}/{self.session}" if tool in BOUND else tool

    def record(self, tool, full=False):
        row = self.cache.get(self.action(tool))
        return row if self.valid(row, full) else None

    def result(self, label, evidence=(), gaps=(), stop="supported"):
        return {"label": label, "session": self.session, "evidence": sorted(evidence),
                "gaps": sorted(gaps), "stop": stop, "trace": list(self.calls), "queries": len(self.cache),
                "wrong_queries": self.wrong}


def assess(replay, atoms, coverage=True):
    evidence, missing = {"request"}, set()
    for atom in atoms:
        tool, name, expected = atom
        row = replay.record(tool, coverage and atom in FULL)
        if not row:
            missing.add(replay.action(tool))
            continue
        actual = row["facts"].get(name)
        if actual is None:
            missing.add(replay.action(tool))
            continue
        if isinstance(expected, tuple):
            op, peer, field = expected
            other = replay.record(peer)
            if not other or other["facts"].get(field) is None:
                missing.add(replay.action(peer))
                continue
            same = actual == other["facts"][field]
            passed = same if op == "eq" else not same
            evidence.add(other["id"])
        elif expected == "positive":
            passed = actual > 0
        elif expected == "present":
            passed = True
        else:
            passed = actual == expected
        if not passed:
            return None
        evidence.add(row["id"])
    return Proof(evidence, missing)


def confirmed_config_blocker(replay):
    ws = replay.record("ws", full=True)
    rules = replay.record("rules", full=True)
    return (ws and ws["facts"].get("received") is False and ws["facts"].get("handshake") is True
            and rules and rules["facts"].get("http") == 200 and rules["facts"].get("has_target") is False)


def hypotheses(replay, scope_gate=False):
    ws_row = replay.record("ws")
    ws = ws_row["facts"] if ws_row else {}
    if not replay.record("request")["facts"]["app_match"]:
        return ("WRONG_APP",)
    if ws.get("received"):
        if "fields" in ws:
            return ("FIELD_MISMATCH",)
        if "sample" in ws:
            return ("APPLICATION_DISPLAY",)
        return ()
    if ws.get("handshake") is False:
        return ("WS_ROUTE_ERROR", "CONSUMER_DOWN", "RESOURCE_EVICTION")
    if ws.get("registry_error"):
        return ("REGISTRY_FAILURE",)
    if ws.get("protocol_error"):
        return ("BUILD_MISMATCH",)
    if scope_gate and confirmed_config_blocker(replay):
        return ("RULE_MISSING", "RULE_NOT_LOADED")
    return tuple(label for label in PROOFS if label not in {
        "WRONG_APP", "FIELD_MISMATCH", "APPLICATION_DISPLAY", "WS_ROUTE_ERROR", "CONSUMER_DOWN",
        "REGISTRY_FAILURE", "BUILD_MISMATCH"})


def inspect(replay, coverage=True, scope_gate=False):
    if "request" in replay.cache and not replay.session:
        return replay.result("UNKNOWN", gaps=["request"], stop="insufficient"), {}
    if not replay.record("ws"):
        return replay.result("UNKNOWN", gaps=[replay.action("ws")], stop="insufficient"), {}
    states = {label: state for label in hypotheses(replay, scope_gate)
              if (state := assess(replay, PROOFS[label], coverage)) is not None}
    ws = replay.record("ws")
    if not states and ws["facts"].get("received") and replay.record("request")["facts"]["app_match"]:
        return replay.result("DELIVERED", [ws["id"], "request"]), {}
    proven = [(label, state) for label, state in states.items() if not state.missing]
    if len(proven) == 1:
        label, state = proven[0]
        return replay.result(label, state.evidence), {}
    if len(proven) > 1:
        return replay.result("UNKNOWN", stop="conflicting"), {}
    gaps = set().union(*(state.missing for state in states.values()))
    if not gaps - replay.cache.keys():
        answer = replay.result("UNKNOWN", gaps=gaps, stop="insufficient")
        if scope_gate and confirmed_config_blocker(replay) and set(states) <= {"RULE_MISSING", "RULE_NOT_LOADED"}:
            answer["confirmed"] = {
                "finding": "目标订阅在当前运行时规则中缺失",
                "evidence": [replay.action("request"), replay.action("ws"), replay.action("rules")],
            }
        return answer, {}
    return None, states


def priority(replay, conditional=True):
    rt = replay.record("rules", full=True)
    src = replay.record("source", full=True)
    ingress = replay.record("ingress")
    ws = replay.record("ws")["facts"]
    if not conditional:
        return ORDER
    if ws.get("handshake") is False:
        return ("ingress", "consumer", "node", *ORDER)
    if rt and rt["facts"].get("has_target") is False:
        return ("deployed", *ORDER)
    if src:
        values = src["facts"]
        if values.get("endpoint"):
            return ("mapper", "broker", *ORDER)
        if values.get("attempts", 0) > 0 and values.get("accepted") == 0:
            return ("producer", *ORDER)
    if ingress:
        return ("consumer", *ORDER)
    return ORDER


def choose(replay, states, policy):
    options = {need for state in states.values() for need in state.missing} - replay.cache.keys()
    rank = {tool: index for index, tool in reversed(list(enumerate(priority(replay, policy != "fixed"))))}
    if policy in ("strong_rule", "strong_rule_gate", "fixed", "no_coverage", "no_binding"):
        return min(options, key=lambda a: (rank[a.split("/")[0]], a))
    if policy in ("scoped", "scoped_gate"):
        # Give precedence to a direct contrast that can complete one of the
        # smallest still viable proofs. Shared-tool frequency is secondary.
        proven_prefix = {a: [len(s.missing) for s in states.values() if a in s.missing] for a in options}
        ws = replay.record("ws")["facts"]
        rules = replay.record("rules", full=True)
        anchored = ws.get("registry_error") or ws.get("protocol_error") or ws.get("handshake") is False
        if rules and rules["facts"].get("has_target") is False or anchored:
            return min(options, key=lambda a: (rank[a.split("/")[0]], min(proven_prefix[a]), a))
        if replay.action("rules") in options and not replay.record("source"):
            return replay.action("rules")
        return min(options, key=lambda a: (min(proven_prefix[a]), rank[a.split("/")[0]], a))
    return min(options, key=lambda a: (
        min(len(s.missing) - len(s.evidence) for s in states.values() if a in s.missing),
        -sum(a in s.missing for s in states.values()), a))


def execute(replay, policy, recommend=None):
    replay.read("request")
    if not replay.session:
        return replay.result("UNKNOWN", gaps=["request"], stop="insufficient")
    if policy == "no_binding":
        replay.session = "s1"
    if len(replay.cache) == replay.budget:
        return replay.result("UNKNOWN", stop="budget")
    replay.read(replay.action("ws"))
    used_model = False
    while True:
        answer, states = inspect(replay, coverage=policy != "no_coverage",
                                 scope_gate=policy in ("scoped_gate", "strong_rule_gate"))
        if answer is not None:
            return answer
        if len(replay.cache) >= replay.budget:
            return replay.result("UNKNOWN", stop="budget")
        option = None
        options = sorted({a for state in states.values() for a in state.missing} - replay.cache.keys())
        if recommend and not used_model and len(options) > 1:
            option = recommend(replay, states, options)
            used_model = True
        replay.read(option if option in options else choose(replay, states, policy))
