"""Offline checks only. Fabricated outputs are test fixtures, never model observations."""
import copy
import json
import unittest

from build import ROOT
from materials import ARMS, lookup_in_prompt, prompt
from score import score_record


class EvidenceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads((ROOT/'fixtures/cases.json').read_text())
        cls.gold = json.loads((ROOT/'fixtures/gold.json').read_text())

    def record(self, task='T01', arm='C0_raw'):
        reference = self.gold[task]
        return {'parsed': {'status': reference['status'],
                           'facts': [{'slot': slot, 'value': copy.deepcopy(f['value']), 'evidence_refs': [f['refs'][0]]}
                                     for slot, f in reference['facts'].items()], 'localization': 'UNKNOWN'},
                'messages': prompt(self.cases[task], arm), 'error': None}

    def test_all_required_target_evidence_remains_visible_and_verbatim(self):
        for task, case in self.cases.items():
            raw = prompt(case, 'C0_raw')
            for arm in ARMS:
                for expected in self.gold[task]['facts'].values():
                    for ref in expected['refs']:
                        original = lookup_in_prompt(raw, ref)
                        retained = lookup_in_prompt(prompt(case, arm), ref)
                        if ref.endswith('/observations'):
                            # Domain projection may omit other subscriptions, but all target items
                            # and observation timestamps must survive, including contradictory ones.
                            def target_view(observations):
                                return [{'time': o.get('_observed_elapsed'), 'app': o.get('app_id'),
                                         'target_items': [item for item in o.get('data', [])
                                                          if (item.get('device_name'), item.get('device_topic')) ==
                                                          (case['task']['anchors']['device'], case['task']['anchors']['topic'])]}
                                        for o in observations]
                            self.assertEqual(target_view(original), target_view(retained), (task, arm, ref))
                        else:
                            self.assertEqual(original, retained, (task, arm, ref))

    def test_generic_compaction_is_lossless(self):
        for case in self.cases.values():
            raw, compact = prompt(case, 'C0_raw'), prompt(case, 'C1_generic_compact')
            self.assertEqual(raw[0], compact[0])
            self.assertEqual(json.loads(raw[1]['content']), json.loads(compact[1]['content']))

    def test_expected_answers_score_in_every_arm(self):
        for task in self.cases:
            for arm in ARMS:
                self.assertTrue(score_record(self.record(task, arm), self.gold[task])['supported_structured_answer'])

    def test_source_and_client_value_swap_is_rejected(self):
        record = self.record()
        record['parsed']['facts'][0]['value'] = 6.2
        scored = score_record(record, self.gold['T01'])
        self.assertTrue(scored['label_match'])
        self.assertFalse(scored['supported_structured_answer'])
        self.assertFalse(scored['facts'][0]['value_correct'])

    def test_correct_value_but_wrong_observation_source_is_rejected(self):
        record = self.record()
        record['parsed']['facts'][0]['evidence_refs'] = self.gold['T01']['facts']['client_max_gap_seconds']['refs']
        scored = score_record(record, self.gold['T01'])
        self.assertTrue(scored['facts'][0]['value_correct'])
        self.assertTrue(scored['facts'][0]['references_visible'])
        self.assertFalse(scored['facts'][0]['references_support_slot'])

    def test_missing_answer_and_duplicate_slot_cannot_pass(self):
        record = self.record()
        record['parsed']['facts'].pop()
        self.assertFalse(score_record(record, self.gold['T01'])['supported_structured_answer'])
        record = self.record()
        record['parsed']['facts'][1] = copy.deepcopy(record['parsed']['facts'][0])
        self.assertFalse(score_record(record, self.gold['T01'])['supported_structured_answer'])

    def test_invalid_json_cannot_fallback_to_gold(self):
        record = self.record()
        record.update(parsed=None, error='invalid_json_object_or_empty_content')
        scored = score_record(record, self.gold['T01'])
        self.assertFalse(scored['label_match'])
        self.assertFalse(scored['supported_structured_answer'])

    def test_boolean_is_not_numeric_timeout(self):
        record = self.record()
        record['parsed']['facts'][2]['value'] = True
        self.assertFalse(score_record(record, self.gold['T01'])['facts'][2]['value_correct'])

    def test_counterfactual_changes_only_client_gap_value(self):
        first, second = self.cases['T01'], self.cases['T02']
        a = {r['tool']: r['payload'] for r in first['records']}
        b = {r['tool']: r['payload'] for r in second['records']}
        self.assertEqual(a['source']['timing_samples'], b['source']['timing_samples'])
        self.assertEqual(self.gold['T01']['facts']['source_max_gap_seconds']['value'], 2.8)
        self.assertEqual(self.gold['T02']['facts']['source_max_gap_seconds']['value'], 2.8)
        self.assertEqual(b['client']['policy_and_events']['max_message_gap_seconds'], 9.4)

    def test_unavailable_is_not_zero_observations(self):
        record = next(r for r in self.cases['T04']['records'] if r['tool']=='ws')
        self.assertTrue(record['payload']['unavailable'])
        self.assertIsNone(record['payload']['sample_count'])
        for arm in ARMS:
            reference = self.gold['T04']['facts']['target_sample_state']['refs'][0]
            self.assertTrue(lookup_in_prompt(prompt(self.cases['T04'], arm), reference))

    def test_no_hidden_source_or_expected_answer_in_prompt(self):
        for task, case in self.cases.items():
            for arm in ARMS:
                messages = prompt(case, arm)
                text = json.dumps(messages, ensure_ascii=False)
                for forbidden in ['/home/buwan/', 'run02', 'run03', 'run04', 'registry503',
                                  'source_manifest', 'source_path', 'expected_status', 'pair_group', 'synthetic_config_uncertainty']:
                    self.assertNotIn(forbidden, text)
                self.assertEqual(messages[0], prompt(case, 'C0_raw')[0])
                user = json.loads(messages[1]['content'])
                self.assertNotIn('status', user['task'])
                self.assertNotIn('id', user['task'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
