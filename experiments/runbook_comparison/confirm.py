"""Replicate the configuration branch on independently captured E5 layouts."""
from collections import defaultdict

from cases import CAPTURED, E5, ROOT, dump, from_capture, load, make_case, raw_sha
from policies import Replay, execute, hypotheses
from score import grade, stats

METHODS = ("strong_rule", "strong_rule_gate", "scoped", "scoped_gate", "no_coverage")


def confirmation():
    results, stress, provenance, config_pairs = [], [], [], {}
    for family in sorted(CAPTURED):
        for layout in range(3):
            source = E5 / "captures" / f"{family}-{layout}.json"
            capture = load(source)
            fault, normal = [from_capture(capture[k]) for k in ("fault", "control")]
            if family in ("F01", "F03"):
                config_pairs.setdefault(layout, {})[family] = {tool: fault[tool]
                                                                 for tool in ("request", "ws", "rules", "source", "deployed")}
            for variant, value in (("fault", fault), ("normal", normal), ("unknown", fault)):
                case, task, records, truth = make_case(family, variant, value)
                for method in METHODS:
                    replay = Replay(task, records, 12)
                    answer = execute(replay, method)
                    row = {"case": f"{case}:{layout}", "method": method, "budget": 12,
                           "result": answer, "requests": []}
                    result = grade(task, records, truth, row)
                    result.update(layout=layout, trace=answer["trace"], gaps=answer["gaps"])
                    results.append(result)
                if family in ("F01", "F03") and variant == "unknown":
                    for mismatch in ("coverage", "epoch", "window", "scope", "status"):
                        old = records["rules"].copy()
                        value = {"coverage": "sample", "epoch": "previous", "window": [-20, -5],
                                 "scope": "other", "status": "unavailable"}
                        records["rules"][mismatch] = value[mismatch]
                        replay = Replay(task, records, 12)
                        for key in ("request", "ws/" + truth["target"], "rules"):
                            replay.read(key)
                        active = hypotheses(replay, scope_gate=True)
                        assert len(active) > 2, (family, layout, mismatch, active)
                        stress.append({"family": family, "layout": layout, "perturbed": mismatch,
                                       "gate_fired": False, "hypotheses": active})
                        records["rules"] = old
            provenance.append({"family": family, "file": str(source), "sha256": raw_sha(source)})
    group, scoped = defaultdict(list), defaultdict(list)
    for result in results:
        group[result["method"]].append(result)
        if result["family"] in ("F01", "F03") and result["variant"] == "unknown":
            scoped[result["method"]].append(result)
    contrasts = []
    for layout, values in sorted(config_pairs.items()):
        missing, stale = values["F01"], values["F03"]
        shared = [tool for tool in ("request", "ws", "rules", "source") if missing[tool] == stale[tool]]
        assert missing["deployed"] != stale["deployed"]
        contrasts.append({"layout": layout, "identical_observations": shared, "distinguishing_tool": "deployed",
                          "deployed_F01": missing["deployed"], "deployed_F03": stale["deployed"]})
    return {"captures": provenance, "config_contrasts": contrasts, "all_metrics": {name: stats(rows) for name, rows in group.items()},
            "config_unknown_metrics": {name: stats(rows) for name, rows in scoped.items()},
            "qualification_stress": stress, "details": results}


if __name__ == "__main__":
    study = confirmation()
    dump(ROOT / "results" / "independent_capture_confirmation.json", study)
    for key in ("all_metrics", "config_unknown_metrics"):
        print(key, {k: (v["correct"], v["n"], v["queries"]) for k, v in study[key].items()})
    print("qualification checks:", len(study["qualification_stress"]))
