"""Evidence-driven and conditional-rule planners on the same replay interface."""
from __future__ import annotations

from dataclasses import dataclass
from operator import eq, gt
from common import Replay, key

METHODS = ("strong_rule", "evidence_graph", "fixed_order", "static_binding", "relaxed_coverage")

# Each row names an observed fact, its requested value and whether absence needs full coverage.
# The executable evaluator below is shared by both complete offline methods.
GOALS = {
    "DELIVERED": (("ws", "delivered", True),),
    "WRONG_APP": (("ws", "delivered", False),),
    "RULE_MISSING": (("ws", "delivered", False), ("rules", "has_target", False), ("deployed", "has_target", False)),
    "RULE_NOT_LOADED": (("ws", "delivered", False), ("rules", "has_target", False), ("deployed", "has_target", True)),
    "SOURCE_IDLE": (("ws", "delivered", False), ("rules", "has_target", True),
                    ("source", "trigger_expected", True), ("source", "attempts", 0)),
    "NORMAL_IDLE": (("ws", "delivered", False), ("source", "trigger_expected", False), ("source", "attempts", 0)),
    "BROKER_MISMATCH": (("ws", "delivered", False), ("rules", "has_target", True), ("source", "attempts", ">0"),
                        ("broker", "endpoint", "mismatch")),
    "REGISTRY_FAILURE": (("ws", "delivered", False), ("ws", "consumer_registry_error", True),
                         ("registry", "http_status", 503)),
    "PRODUCER_DOWN": (("ws", "delivered", False), ("rules", "has_target", True), ("source", "attempts", ">0"),
                      ("source", "accepted", 0), ("producer", "running", False)),
    "BUILD_MISMATCH": (("ws", "delivered", False), ("ws", "protocol_rejection", True),
                       ("build", "protocol", "incompatible")),
}

STATIC_ORDER = ("request", "ws", "rules", "deployed", "source", "registry", "producer",
                "broker", "mapper", "release", "build")


@dataclass(frozen=True)
class Assessment:
    evidence: tuple[str, ...]
    missing: tuple[str, ...]


class Investigation:
    def __init__(self, task, records, method, budget):
        self.task = task
        self.replay = Replay(task, records, budget)
        self.method = method
        self.facts = self.replay.cache
        self.paths = task["graph"]["paths"]
        self.client = self.replay.catalog[key("request", task["client"])]["subject"]
        self.path = None
        self.actions = {}
        self.states = []

    def eligible(self, path):
        start, end = self.task["window"]
        return (path["scope"] == self.task["scope"] and path["epoch"] == self.task["epoch"]
                and path["window"][0] < end and path["window"][1] > start)

    def qualify(self, action, full=False):
        row = self.facts.get(action)
        if not row or row["status"] != "ok" or row["scope"] != self.task["scope"] or row["epoch"] != self.task["epoch"]:
            return None
        start, end = self.task["window"]
        left, right = row["window"]
        if left >= end or right <= start:
            return None
        if full and self.method != "relaxed_coverage":
            if row["coverage"] != "complete" or left > start or right < end:
                return None
        return row

    def bind(self):
        observed = self.qualify(key("request", self.client))
        usable = [path for path in self.paths if self.eligible(path)]
        if not observed:
            return None
        if self.method == "static_binding":
            return usable[0] if usable else None
        candidates = [path for path in usable if path["session"] == observed["values"].get("session")
                      and path["consumer"] == observed["values"].get("consumer")]
        return candidates[0] if len(candidates) == 1 else None

    def bind_actions(self):
        self.path = self.bind()
        self.actions = {tool: action for action, spec in self.replay.catalog.items()
                        if (tool := spec["tool"]) not in ("ws", "producer", "mapper", "build")}
        if self.path:
            for tool, role in (("ws", "session"), ("producer", "producer"), ("mapper", "mapper"),
                               ("build", "consumer")):
                self.actions[tool] = key(tool, self.path[role])

    def needs(self, tool, fact, expected):
        action = self.actions[tool]
        # A positive receipt/attempt is a witness; an absence requires full coverage.
        full = (tool, fact, expected) in {
            ("ws", "delivered", False), ("rules", "has_target", False),
            ("deployed", "has_target", False), ("source", "attempts", 0),
            ("source", "accepted", 0),
        }
        observed = self.qualify(action, full)
        if observed is None or observed["values"].get(fact) is None:
            return Assessment((), (action,))
        actual = observed["values"][fact]
        if expected not in ("mismatch", "incompatible"):
            compare = gt if expected == ">0" else eq
            threshold = 0 if expected == ">0" else expected
            return Assessment((observed["id"],), ()) if compare(actual, threshold) else None
        peer_type = "mapper" if expected == "mismatch" else "release"
        peer_action = self.actions[peer_type]
        other = self.qualify(peer_action)
        if other is None:
            return Assessment((observed["id"],), (peer_action,))
        other_value = other["values"].get(fact)
        if other_value is None:
            return Assessment((observed["id"],), (peer_action,))
        if expected == "incompatible":
            built = observed["values"].get("build")
            approved = other["values"].get("approved_build")
            if not built or not approved:
                return None
            if built == approved:
                return None
        return Assessment((observed["id"], other["id"]), ()) if actual != other_value else None

    def assess(self, label):
        req = self.qualify(self.actions["request"])
        wrong_app = req["values"]["actual_app"] != self.task["application"]
        # Successful delivery takes precedence over diagnostic errors elsewhere.
        if label not in ("WRONG_APP", "DELIVERED") and wrong_app:
            return None
        if label == "WRONG_APP" and not wrong_app:
            return None
        if label == "DELIVERED" and wrong_app:
            return None
        obs = self.qualify(self.actions["ws"])
        if obs and not obs["values"]["delivered"] and not wrong_app:
            if obs["values"].get("consumer_registry_error") and label != "REGISTRY_FAILURE":
                return None
            if obs["values"].get("protocol_rejection") and label != "BUILD_MISMATCH":
                return None
        evidence, missing = [req["id"]], []
        for row in GOALS[label]:
            result = self.needs(*row)
            if result is None:
                return None
            evidence.extend(result.evidence)
            missing.extend(result.missing)
        return Assessment(tuple(sorted(set(evidence))), tuple(sorted(set(missing))))

    def candidates(self):
        return {label: result for label in GOALS if (result := self.assess(label)) is not None}

    def fixed_rule(self, unresolved):
        """Conditional rule SOP. Reads the same semantic facts, shares cache and stops early."""
        action = self.actions
        options = {candidate for row in unresolved.values() for candidate in row.missing}
        rule_result = self.qualify(action["rules"])
        source = self.qualify(action["source"])
        ws = self.qualify(action["ws"])
        values = ws["values"] if ws else {}
        if action["ws"] not in self.facts and action["ws"] in options:
            return action["ws"]
        if values.get("consumer_registry_error"):
            order = ("registry", "rules", "source", "producer")
        elif values.get("protocol_rejection"):
            order = ("build", "release", "rules", "source")
        elif rule_result and rule_result["values"]["has_target"] is False:
            order = ("deployed", "source", "registry", "producer")
        elif source and source["values"]["attempts"] > 0 and source["values"]["accepted"] == 0:
            order = ("producer", "broker", "mapper", "registry")
        else:
            order = ("rules", "source", "broker", "mapper", "producer", "deployed", "registry")
        return next((action[tool] for tool in (*order, *STATIC_ORDER)
                     if action[tool] in options and action[tool] not in self.facts), None)

    def choose(self, unresolved):
        if self.method == "strong_rule":
            return self.fixed_rule(unresolved)
        scores = {}
        for row in unresolved.values():
            for action in row.missing:
                if action not in self.facts:
                    scores.setdefault(action, []).append((len(row.missing), len(row.evidence)))
        if not scores:
            return None
        if self.method == "fixed_order":
            return min(scores, key=lambda action: (STATIC_ORDER.index(action.split("/")[0]), action))
        # Prioritize steps near a well-supported conclusion, then steps reusable across conclusions.
        # No predicted result, deployment answer or held-out case family participates.
        return min(scores, key=lambda action: (min(n - e for n, e in scores[action]), -len(scores[action]), action))

    def answer(self, label, evidence=(), gaps=(), stop="supported"):
        return {"label": label, "session": self.path["session"] if self.path else None,
                "evidence": sorted(set(evidence)), "gaps": sorted(set(gaps)), "stop": stop,
                "calls": self.replay.calls, "queries": self.replay.queries, "method": self.method,
                "states": self.states}

    def run(self):
        request = key("request", self.client)
        if self.replay.budget < 1:
            return self.answer("UNKNOWN", stop="budget")
        self.replay.call(request)
        self.bind_actions()
        if not self.path:
            return self.answer("UNKNOWN", gaps=(request,), stop="missing_binding")
        while True:
            possible = self.candidates()
            proven = {label: row for label, row in possible.items() if not row.missing}
            gaps = {action for row in possible.values() for action in row.missing}
            self.states.append({"queries": self.replay.queries, "session": self.path["session"],
                                "open": sorted(possible), "gaps": sorted(gaps)})
            if len(proven) == 1:
                label, row = next(iter(proven.items()))
                return self.answer(label, evidence=row.evidence)
            if len(proven) > 1:
                return self.answer("UNKNOWN", gaps=gaps, stop="conflicting")
            step = self.choose(possible)
            if step is None:
                return self.answer("UNKNOWN", gaps=gaps, stop="insufficient")
            if self.replay.queries >= self.replay.budget:
                return self.answer("UNKNOWN", gaps=gaps, stop="budget")
            self.replay.call(step)


def run_case(task, records, method, budget):
    if method not in METHODS:
        raise ValueError(method)
    return Investigation(task, records, method, budget).run()
