import unittest
from copy import deepcopy

from planning import PREVIOUS, Replay, load, pick_discriminative, program
from policies import inspect
from explanation import present
from score import grade


class DiscriminativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks, cls.observations, cls.refs = (
            load(PREVIOUS / "fixtures" / f"{part}.json")
            for part in ("tasks", "observations", "reference")
        )

    def get(self, family, variant="fault"):
        case = next(case for case, ref in self.refs.items()
                    if (ref["family"], ref["variant"]) == (family, variant))
        return case, self.tasks[case], self.observations[case]

    def test_deployment_contrast_follows_shared_runtime_prerequisite(self):
        for family in ("F01", "F03"):
            _, task, observations = self.get(family)
            _, result, trace = program(task, observations, "discriminative", 4)
            self.assertEqual(result["trace"][2:], ["rules", "deployed"])
            self.assertEqual(trace[-1]["chosen"], "deployed")
            self.assertGreater(trace[-1]["scores"]["deployed"][0], 0)

    def test_same_no_data_reason_reaches_correct_edge_with_evidence(self):
        for family in ("F14", "F15"):
            case, task, observations = self.get(family)
            _, result, _ = program(task, observations, "discriminative", 8)
            trial = {"case": case, "method": "discriminative", "budget": 8, "result": result, "requests": []}
            self.assertTrue(grade(task, observations, self.refs[case], trial)["correct"])

    def test_explanation_cannot_change_label_session_or_references(self):
        _, task, observations = self.get("F03")
        _, result, _ = program(task, observations, "discriminative", 4)
        saved = deepcopy(result)
        payload = {"style": "evidence_first", "focus": "deployed", "label": "RULE_MISSING",
                   "session": "another", "text": "new unverified assertion"}
        user_result = present(result, payload)
        self.assertEqual(result, saved)
        self.assertEqual(user_result["label"], result["label"])
        self.assertEqual(user_result["session"], result["session"])
        self.assertEqual(user_result["evidence"][0], "deployed")
        self.assertCountEqual(user_result["evidence"], result["evidence"])
        self.assertNotIn(payload["text"], user_result["text"])

    def test_invalid_explanation_preference_falls_back_without_losing_unknown(self):
        _, task, observations = self.get("F03", "unknown")
        _, result, _ = program(task, observations, "discriminative", 8)
        rendered = present(result, {"style": "anything", "focus": "fake"})
        self.assertEqual(rendered["label"], "UNKNOWN")
        self.assertFalse(rendered["model_style_accepted"])
        self.assertEqual(rendered["gaps"], ["deployed"])
        self.assertIn("目标订阅在当前运行时规则中缺失", rendered["text"])

    def test_selector_does_not_need_or_peek_at_future_tool_responses(self):
        _, task, records = self.get("F01")
        for unqueried_value in (True, False):
            hidden = deepcopy(records)
            hidden["deployed"]["facts"]["has_target"] = unqueried_value
            runtime = Replay(task, hidden, 8)
            runtime.read("request")
            runtime.read(runtime.action("ws"))
            runtime.read("rules")
            _, states = inspect(runtime, scope_gate=True)
            self.assertEqual(set(states), {"RULE_MISSING", "RULE_NOT_LOADED"})
            self.assertEqual(pick_discriminative(runtime, states, {"deployed"})[0], "deployed")


if __name__ == "__main__":
    unittest.main()
