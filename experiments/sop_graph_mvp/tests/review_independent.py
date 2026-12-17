"""Independent behavioral audits. Does not modify implementation or fixtures.

Run: python -B experiments/sop_graph_mvp/tests/review_independent.py
These are development regression checks, not held-out diagnostic evaluation.
"""
from __future__ import annotations
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import engine


class IndependentReview(unittest.TestCase):
    def setUp(self):
        self.graph, self.datasets, self.sops = engine.environment()
        self.rows = engine.load(ROOT / "fixtures/tasks.json")
        self.task = copy.deepcopy(self.rows[0]["public"])

    def planner(self, method="graph_sop", graph=None, tools=None, sops=None):
        graph = graph or self.graph
        return engine.Planner(graph, tools or engine.ReplayTools(graph, self.datasets),
                              self.sops if sops is None else sops, method)

    def test_task_identifier_is_not_a_decision_input(self):
        expected = self.planner().run(self.task)
        altered = copy.deepcopy(self.task)
        altered["id"] = "arbitrary-hidden-label-do-not-use"
        actual = self.planner().run(altered)
        self.assertEqual(expected["status"], actual["status"])
        self.assertEqual(expected["conclusions"], actual["conclusions"])
        self.assertEqual([x["action"] for x in expected["trace"]],
                         [x["action"] for x in actual["trace"]])

    def test_cross_window_planner_state_is_not_reused(self):
        planner = self.planner()
        planner.run(self.task)
        boundaries = [x for x in self.datasets[self.task["scope"]]["events"]
                      if x["kind"] == "phase_started"]
        left = next(x["elapsed"] for x in boundaries if x["phase"] == "silent")
        right = next(x["elapsed"] for x in boundaries if x["phase"] == "merge")
        quiet = copy.deepcopy(self.task)
        quiet["window"] = {"start": left + .2, "end": right - .05}
        reused = planner.run(quiet)
        fresh = self.planner().run(quiet)
        self.assertEqual("UNKNOWN", fresh["status"])
        self.assertEqual(fresh["status"], reused["status"])

    def test_zero_budget_does_not_query_a_tool(self):
        for method in ("full_sop", "parameterized_rule_sop", "graph_sop"):
            task = copy.deepcopy(self.task)
            task["tool_budget"] = 0
            result = self.planner(method).run(task)
            self.assertEqual(0, result.get("leaf_calls", 0), method)
            self.assertEqual("UNKNOWN", result["status"], method)

    def test_ground_cache_distinguishes_anchors(self):
        tools = engine.ReplayTools(self.graph, self.datasets)
        first = tools.call("ground", None, self.task)
        other = copy.deepcopy(self.task)
        other["anchors"] = {"app": "nf", "device": "d1", "topic": "event_tick",
                            "session": "nf-epoch0"}
        second = tools.call("ground", None, other)
        self.assertNotEqual([x["rule"] for x in first["contexts"]],
                            [x["rule"] for x in second["contexts"]])
        self.assertFalse(tools.calls[-1]["cache_hit"])

    def test_removing_graph_binding_edge_changes_plan(self):
        data = engine.load(ROOT / "graph/business_graph.json")
        app = next(n for n in data["nodes"] if n["scope"] == self.task["scope"]
                   and n["kind"] == "Application"
                   and n["name"] == self.task["anchors"]["app"])
        data["edges"] = [e for e in data["edges"]
                         if not (e["start"] == app["id"] and e["type"] == "HAS_RULE")]
        result = self.planner(graph=engine.Graph(data)).run(self.task)
        self.assertEqual([], result["contexts"])
        self.assertEqual("UNKNOWN", result["status"])

    def test_cross_scope_edge_does_not_bind(self):
        data = engine.load(ROOT / "graph/business_graph.json")
        app = next(n for n in data["nodes"] if n["scope"] == self.task["scope"]
                   and n["kind"] == "Application"
                   and n["name"] == self.task["anchors"]["app"])
        for edge in data["edges"]:
            if edge["start"] == app["id"] and edge["type"] == "HAS_RULE":
                edge["scope"] = "other-scope-never-equivalent"
        result = self.planner(graph=engine.Graph(data)).run(self.task)
        self.assertEqual([], result["contexts"])
        self.assertEqual("UNKNOWN", result["status"])

    def test_unsatisfied_sop_dependency_blocks_observation(self):
        sops = copy.deepcopy(self.sops)
        for sop in sops:
            for step in sop["steps"]:
                if step["tool"] == "ws":
                    step["prerequisites"].append("unavailable-review-evidence")
        result = self.planner(sops=sops).run(self.task)
        self.assertNotIn("ws", [x["action"] for x in result["trace"]])
        self.assertEqual("UNKNOWN", result["status"])

    def test_public_execution_does_not_expose_run_or_synthetic_answer_names(self):
        # The audit wrapper may know provenance; the method-visible replay must not.
        for row in self.rows:
            if not row.get("llm_safe"):
                continue
            result = self.planner().run(row["public"])
            public = json.dumps({"task": row["public"], "facts": result.get("facts"),
                                 "trace": result.get("tool_trace")}, ensure_ascii=False)
            for hidden in ("run02", "run03", "run04", "synthetic_config_uncertainty",
                           "registry503", "source_path", "expected_status"):
                self.assertNotIn(hidden, public)

    def test_typed_device_namespace_filters_only_device(self):
        data = engine.load(ROOT / "graph/business_graph.json")
        ctx = self.graph.ground(self.task["scope"], self.task["anchors"],
                                self.task["window"])["contexts"][0]
        device = next(n for n in data["nodes"] if n["id"] == ctx["device"])
        device["attrs"]["namespace"] = "ns-a"
        decoy = copy.deepcopy(device)
        decoy["id"] += "-other-uid"
        decoy["attrs"]["namespace"] = "ns-b"
        data["nodes"].append(decoy)
        data["edges"].append({"scope": self.task["scope"], "start": ctx["channel"],
                              "end": decoy["id"], "type": "FOR_DEVICE",
                              "fact_class": "inferred", "source": "review_fixture"})
        graph = engine.Graph(data)
        anchors = dict(self.task["anchors"], device_namespace="ns-a")
        exact = graph.ground(self.task["scope"], anchors, self.task["window"])
        self.assertEqual([device["id"]], [c["device"] for c in exact["contexts"]])
        ambiguous = graph.ground(self.task["scope"], self.task["anchors"], self.task["window"])
        self.assertTrue(ambiguous["contexts"])
        self.assertTrue(all(c["device"] is None for c in ambiguous["contexts"]))

    def test_pre_session_window_cannot_use_later_observations(self):
        ctx = self.graph.ground(self.task["scope"], self.task["anchors"],
                                self.task["window"])["contexts"][0]
        opening = self.graph.obj(ctx, "session")["attrs"]["opened_elapsed"]
        task = copy.deepcopy(self.task)
        task["window"] = {"start": 0, "end": opening / 2}
        result = self.planner().run(task)
        self.assertEqual("UNKNOWN", result["status"])
        self.assertNotIn("ws", [x["action"] for x in result["trace"]])

    def test_derived_branch_is_independent_of_source_ws_execution_order(self):
        sops = copy.deepcopy(self.sops)
        for sop in sops:
            for step in sop["steps"]:
                if step["tool"] == "source":
                    step["priority"] = -100
                if step["tool"] == "ws":
                    step["priority"] = 1000
        result = self.planner(sops=sops).run(self.task)
        actions = [x["action"] for x in result["trace"]]
        self.assertEqual("CONTENT_VIOLATION", result["status"])
        self.assertLess(actions.index("source"), actions.index("ws"))
        self.assertIn("related_rules", actions)

    def test_false_step_guard_prevents_tool_execution(self):
        sops = copy.deepcopy(self.sops)
        for sop in sops:
            for step in sop["steps"]:
                if step["tool"] == "ws":
                    step["applicability"] = {"status_in": ["unreachable-review-state"]}
        result = self.planner(sops=sops).run(self.task)
        self.assertNotIn("ws", [x["action"] for x in result["trace"]])
        self.assertEqual("UNKNOWN", result["status"])

    def test_warm_control_error_does_not_become_delivery_failure(self):
        task = next(r["public"] for r in self.rows
                    if r["public"]["symptoms"] == ["no_update"]
                    and r["public"]["anchors"]["app"] == "nf"
                    and r["public"]["anchors"]["device"] == "d0")
        for method in ("full_sop", "parameterized_rule_sop", "graph_sop"):
            self.assertEqual("OBSERVED_PASS_WITH_CONTROL_ERROR",
                             self.planner(method).run(task)["status"])

    def test_unknown_configuration_is_not_a_content_fault(self):
        task = next(r["public"] for r in self.rows
                    if r["source_kind"] == "synthetic_config_uncertainty_on_historical_capture")
        # The provenance selector above belongs to this audit, not planner input.
        result = self.planner().run(task)
        self.assertEqual("UNKNOWN", result["status"])
        self.assertTrue(all(c["localization"] == "UNKNOWN" for c in result["conclusions"]))

    def test_shared_stream_gap_is_not_per_device_gap(self):
        task = next(r["public"] for r in self.rows
                    if r["public"]["symptoms"] == ["intermittent"])
        datasets = copy.deepcopy(self.datasets)
        datasets[task["scope"]]["history_source"] = [
            {"device": device, "seq": i + 1, "t": start + 3.1 * i}
            for device, start in (("sensor0", 0.0), ("sensor1", 1.55))
            for i in range(4)]
        tools = engine.ReplayTools(self.graph, datasets)
        result = self.planner(tools=tools).run(task)
        self.assertEqual("UNKNOWN", result["status"])

    def test_historical_aggregate_is_not_reused_for_narrow_window(self):
        task = copy.deepcopy(next(r["public"] for r in self.rows
                                  if r["public"]["symptoms"] == ["intermittent"]))
        task["window"] = {"start": 1.0, "end": 2.0}
        result = self.planner().run(task)
        self.assertEqual("UNKNOWN", result["status"])

    def test_same_name_consumer_requires_correct_instance_identity(self):
        data = engine.load(ROOT / "graph/business_graph.json")
        ctx = self.graph.ground(self.task["scope"], self.task["anchors"],
                                self.task["window"])["contexts"][0]
        actual = self.graph.links(ctx["session"], "HANDLED_BY", self.task["scope"])[0]
        decoy = copy.deepcopy(actual)
        decoy["id"] += "-different-pod-uid"
        decoy["attrs"] = dict(decoy["attrs"], namespace="different-namespace", pod_uid="other")
        data["nodes"].append(decoy)
        graph = engine.Graph(data)
        exact = dict(self.task["anchors"], consumer_instance=actual["id"])
        wrong = dict(self.task["anchors"], consumer_instance=decoy["id"])
        good = graph.ground(self.task["scope"], exact, self.task["window"])
        bad = graph.ground(self.task["scope"], wrong, self.task["window"])
        self.assertTrue(all(c["session"] for c in good["contexts"]))
        self.assertTrue(all(c["session"] is None for c in bad["contexts"]))

    def test_sop_goal_change_alters_early_stop(self):
        sops = copy.deepcopy(self.sops)
        for sop in sops:
            sop["goals"] = [{"id": "review-rule-only", "required_provides": ["rule_read"]}]
        result = self.planner(sops=sops).run(self.task)
        self.assertEqual(["ground", "rule"], [x["action"] for x in result["trace"]])
        self.assertEqual("UNKNOWN", result["status"])

    def test_tool_cache_distinguishes_version(self):
        tools = engine.ReplayTools(self.graph, self.datasets)
        tools.call("ground", None, self.task, version="v1")
        tools.call("ground", None, self.task, version="v1")
        self.assertTrue(tools.calls[-1]["cache_hit"])
        tools.call("ground", None, self.task, version="v2")
        self.assertFalse(tools.calls[-1]["cache_hit"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
