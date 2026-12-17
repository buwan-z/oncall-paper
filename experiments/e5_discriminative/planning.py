"""Select queries from explicit proof contrasts without consulting replay outcomes."""
from __future__ import annotations

import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREVIOUS = ROOT.parent / "runbook_comparison"
sys.path.insert(0, str(PREVIOUS))

from cases import E5, CAPTURED, dump, from_capture, id_for, load, make_case
from policies import PROOFS, Replay, choose, confirmed_config_blocker, inspect

METHODS = ("strong_rule", "fixed_sop", "discriminative")
BUDGETS = (4, 6, 8, 12)


def proof_requirements(runtime, label, proof):
    """Include both endpoints of a comparison in its outstanding work."""
    needed = set(proof.missing)
    signatures = defaultdict(dict)
    for tool, field, value in PROOFS[label]:
        action = runtime.action(tool)
        if isinstance(value, tuple):
            op, peer, peer_field = value
            other = runtime.record(peer)
            peer_action = runtime.action(peer)
            if not other or other["facts"].get(peer_field) is None:
                needed.add(peer_action)
            elif op == "eq":
                signatures[action][field] = other["facts"][peer_field]
            continue
        signatures[action][field] = value
    return needed, signatures


def incompatible(left, right):
    """Only compare outcomes expressed on the same field of the same tool."""
    if left == right or left == "present" or right == "present":
        return False
    if left == "positive" or right == "positive":
        other = right if left == "positive" else left
        return isinstance(other, int) and not isinstance(other, bool) and other <= 0
    return True


def pick_discriminative(runtime, states, options):
    requirements = {label: proof_requirements(runtime, label, proof) for label, proof in states.items()}
    direct = defaultdict(float)
    prerequisite = defaultdict(float)
    for left, right in combinations(requirements, 2):
        left_needs, left_signatures = requirements[left]
        right_needs, right_signatures = requirements[right]
        for action in options & left_signatures.keys() & right_signatures.keys():
            a, b = left_signatures[action], right_signatures[action]
            if not any(incompatible(a[field], b[field]) for field in a.keys() & b.keys()):
                continue
            # If both reasons first need the same other evidence, check that
            # prerequisite before spending a query on their difference.
            shared = (left_needs & right_needs) - {action}
            if shared:
                for pending in shared & options:
                    prerequisite[pending] += 1 / len(shared)
            else:
                direct[action] += 1

    scores = {}
    for action in options:
        active = [(need, states[label]) for label, (need, _) in requirements.items()
                  if action in need and not need.intersection(runtime.cache)]
        closes = sum(need == {action} for need, _ in active)
        # One returned witness can close a very short proof. Preserve that
        # option while favoring comparisons that can distinguish several causes.
        distance = sum(1 / len(need) for need, _ in active)
        scores[action] = (
            direct[action] + prerequisite[action],
            closes,
            distance,
            len(active),
        )
    selected = min(options, key=lambda action: (*(-value for value in scores[action]), action))
    return selected, scores


def decision(runtime):
    if "request" not in runtime.cache:
        return None, {"request"}
    if not runtime.session:
        return runtime.result("UNKNOWN", gaps=["request"], stop="insufficient"), set()
    ws = runtime.action("ws")
    if ws not in runtime.cache:
        return None, {ws}
    result, states = inspect(runtime, scope_gate=True)
    if result:
        return result, set()
    options = {need for proof in states.values() for need in proof.missing} - runtime.cache.keys()
    return None, options


def program(task, records, policy, budget):
    runtime = Replay(task, records, budget)
    selection = []
    while True:
        result, options = decision(runtime)
        if result is not None:
            return runtime, result, selection
        if len(runtime.calls) >= budget or not options:
            result = runtime.result("UNKNOWN", gaps=options, stop="budget" if options else "insufficient")
            return runtime, result, selection
        if len(options) == 1 and ("request" in options or runtime.action("ws") in options):
            action = next(iter(options))
        else:
            _, states = inspect(runtime, scope_gate=True)
            if policy == "discriminative":
                action, scores = pick_discriminative(runtime, states, options)
                selection.append({"candidates": sorted(states), "scores": scores, "chosen": action})
            elif policy == "fixed_sop":
                # The upstream name `fixed` uses static order; the evidence gate
                # and stopping condition above still match both other methods.
                action = choose(runtime, states, "fixed")
            elif policy == "strong_rule":
                action = choose(runtime, states, "strong_rule_gate")
            else:
                raise ValueError(policy)
        runtime.read(action)


def dataset_confirmation():
    """Replay other captures of six families, keeping each capture group intact."""
    tasks, records, refs = {}, {}, {}
    for family in sorted(CAPTURED):
        for layout in range(3):
            path = E5 / "captures" / f"{family}-{layout}.json"
            capture = load(path)
            fault, normal = [from_capture(capture[name]) for name in ("fault", "control")]
            for variant, values in zip(("fault", "normal", "unknown"), (fault, normal, fault)):
                _, task, observations, reference = make_case(family, variant, values)
                case = id_for("confirm", family, layout, variant)
                tasks[case], records[case] = task, observations
                refs[case] = {**reference, "source": "existing_isolated_capture", "group": f"{family}-{layout}"}
    return tasks, records, refs
