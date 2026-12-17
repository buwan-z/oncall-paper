"""Post-hoc analyzer regression checks, separate from the 11 pre-run tests."""
import json
import unittest

from build import ROOT
from materials import prompt
from score import citation_support
from sensitivity import normalize_ref


class SensitivityChecks(unittest.TestCase):
    def setUp(self):
        cases = json.loads((ROOT/'fixtures/cases.json').read_text())
        self.gold = json.loads((ROOT/'fixtures/gold.json').read_text())['T01']['facts']
        self.messages = prompt(cases['T01'], 'C0_raw')

    def test_payload_prefix_repair_is_only_path_normalization(self):
        canonical = self.gold['client_max_gap_seconds']['refs'][0]
        alternative = canonical.replace('#/', '#/payload/', 1)
        self.assertEqual(normalize_ref(alternative, self.messages), (canonical, True, True))

    def test_wrong_source_stays_unsupported_after_path_normalization(self):
        wrong = self.gold['client_max_gap_seconds']['refs'][0].replace('#/', '#/payload/', 1)
        normalized, _, visible = normalize_ref(wrong, self.messages)
        self.assertTrue(visible)
        self.assertEqual(citation_support(normalized, 'source_max_gap_seconds', self.gold['source_max_gap_seconds'], self.messages), (True, False))

    def test_unknown_path_is_not_invented(self):
        self.assertEqual(normalize_ref('E999#/payload/unavailable', self.messages),
                         ('E999#/payload/unavailable', False, False))


if __name__ == '__main__':
    unittest.main(verbosity=2)
