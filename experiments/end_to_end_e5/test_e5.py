import unittest
from copy import deepcopy

from common import ROOT, action_catalog, key, load
from freeze import captured_values, make_case, synthetic_values
from model_run import base_messages
from planner import run_case
from score import score, wrong_queries


class E5Tests(unittest.TestCase):
    def make(self, family="F06", variant="fault", layout=2):
        raw_variant = "fault" if variant == "unknown" else variant
        return make_case(family, layout, variant, synthetic_values(family, raw_variant, layout),
                         "synthetic", "test")

    def test_broker_mismatch_requires_both_sides(self):
        task, records, reference = self.make()
        for method in ("evidence_graph", "strong_rule"):
            result = run_case(task, records, method, 12)
            self.assertTrue(score(task, reference, result)["correct"])
            self.assertIn(key("mapper", reference["actual"]["mapper"]), {c["action"] for c in result["calls"]})
            self.assertIn(key("broker", task["device"]), {c["action"] for c in result["calls"]})

    def test_observed_pass_despite_build_drift(self):
        task, records, reference = self.make("F17", "normal")
        result = run_case(task, records, "evidence_graph", 12)
        self.assertEqual(result["label"], "DELIVERED")
        self.assertTrue(score(task, reference, result)["correct"])
        self.assertEqual(result["queries"], 2)

    def test_unavailable_is_unknown_and_budget_is_separate(self):
        task, records, reference = self.make("F06", "unknown")
        self.assertTrue(score(task, reference, run_case(task, records, "evidence_graph", 12))["correct"])
        self.assertFalse(score(task, reference, run_case(task, records, "evidence_graph", 1))["correct"])

    def test_partial_zero_cannot_support_absence(self):
        raw = load(ROOT / "captures" / "F05-2.json")["fault"]
        task, records, reference = make_case("F05", 2, "unknown", captured_values(raw), "captured", "test")
        strict = run_case(task, records, "evidence_graph", 12)
        relaxed = run_case(task, records, "relaxed_coverage", 12)
        self.assertTrue(score(task, reference, strict)["correct"])
        self.assertEqual(relaxed["label"], "SOURCE_IDLE")
        self.assertTrue(score(task, reference, relaxed)["wrong_certainty"])

    def test_correct_label_without_cited_receiver_observation_fails(self):
        task, records, reference = self.make("F17", "normal")
        cooked = run_case(task, records, "strong_rule", 12)
        cooked["evidence"] = [records[key("request", task["client"])]["id"]]
        self.assertFalse(score(task, reference, cooked)["correct"])

    def test_decoy_query_only_wrong_if_known_excluded(self):
        task, records, reference = self.make()
        other = next(p for p in task["graph"]["paths"] if p != reference["actual"] and
                     p["scope"] == task["scope"] and p["window"] == task["window"])
        decoy = key("ws", other["session"])
        request = key("request", task["client"])
        actions = [{"action": k, "record": records[k], "leaf": True} for k in (decoy, request)]
        self.assertEqual(wrong_queries(task, {"calls": actions}), 0)
        self.assertEqual(wrong_queries(task, {"calls": list(reversed(actions))}), 1)

    def test_cross_scope_cannot_support_delivery(self):
        task, records, reference = self.make("F17", "normal")
        records = deepcopy(records)
        records[key("ws", reference["actual"]["session"])]["scope"] = "other"
        result = run_case(task, records, "evidence_graph", 12)
        self.assertNotEqual(result["label"], "DELIVERED")
        self.assertFalse(score(task, reference, result)["correct"])

    def test_preview_uses_same_public_actions_and_excludes_gold(self):
        task, _, _ = self.make()
        text = base_messages(task, "react")[1]["content"]
        self.assertIn(next(iter(action_catalog(task))), text)
        self.assertNotIn("source_ref", text)
        self.assertNotIn("gold", text)


if __name__ == "__main__":
    unittest.main()
