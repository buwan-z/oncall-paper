"""Behavior and counterexample checks, separate from benchmark scores."""
from __future__ import annotations

import copy
import random
import unittest
from unittest.mock import patch

from binding import graph_bind, SQLBinder
from build import make_case
from catalog import catalog, condition
from common import ROOT, FAMILIES, load
from engine import Replay, run
from evidence import evaluate
from support import supported


class Mechanisms(unittest.TestCase):
    def case(self, family='target_mismatch', layout=3, candidates=4, targets=2):
        return make_case(family, candidates, targets, layout)

    def run_case(self, public, method='adaptive', budget=64, size=24):
        return run(public, catalog()[:size], method, budget)

    def test_core_mechanisms_and_counterexamples(self):
        for family in FAMILIES:
            for layout in range(4):
                p, g, _ = self.case(family, layout)
                for method in ('full_sop', 'rule_graph', 'rule_sql', 'adaptive'):
                    r = self.run_case(p, method)
                    self.assertEqual({k: x['status'] for k, x in r['targets'].items()},
                                     {k: x['label'] for k, x in g['targets'].items()}, (family, layout, method))

    def test_all_public_graph_and_sql_bindings_agree(self):
        cases = load(ROOT/'fixtures/public_cases.json')
        for p in cases.values():
            sql = SQLBinder(p['graph'])
            try:
                for t in p['task']['targets']:
                    self.assertEqual(graph_bind(p['graph'], p['task'], t), sql.bind(p['task'], t))
            finally:
                sql.close()

    def test_all_sop_applicability_and_exclusion_examples(self):
        sops = {s['id']: s for s in catalog()}
        examples = load(ROOT/'fixtures/sop_examples.json')
        self.assertEqual(len(examples), 48)
        for e in examples:
            sop = sops[e['sop_id']]
            applicable = bool(set(e['symptoms']) & set(sop['symptoms_any'])) and condition(sop, e['facts']) is True
            self.assertEqual(applicable, e['applicable'], e['sop_id'])
            self.assertTrue(sop['steps'])

    def test_libraries_are_nested_and_do_not_change_public_tasks(self):
        sops = catalog()
        self.assertEqual(len({s['id'] for s in sops}), 24)
        self.assertEqual(len({(s['condition']['path'], str(s['condition']['equals'])) for s in sops[8:]}), 16)
        p, g, _ = self.case('content_violation', 2)
        before = copy.deepcopy(p)
        for size in (8, 16, 24):
            r = self.run_case(p, size=size)
            self.assertEqual({k: x['status'] for k, x in r['targets'].items()}, {k: x['label'] for k, x in g['targets'].items()})
        self.assertEqual(p, before)

    def test_shared_requests_have_one_physical_execution(self):
        p, _, _ = self.case(targets=4)
        r = self.run_case(p)
        requests = [x['request'] for x in r['trace']]
        self.assertEqual(sum(x['tool'] == 'session' for x in requests), 1)
        self.assertEqual(sum(x['tool'] == 'ws' for x in requests), 1)
        self.assertEqual(sum(x['tool'] == 'source' for x in requests), 4)
        self.assertEqual(r['repeated_queries'], 0)
        self.assertTrue(any(len(x['owners']) > 1 for x in r['trace']))

    def test_disabling_sharing_preserves_quality_with_sufficient_budget(self):
        p, _, _ = self.case(targets=4)
        shared = self.run_case(p, size=16)
        separate = self.run_case(p, 'without_sharing', budget=256, size=16)
        self.assertEqual([x['status'] for x in shared['targets'].values()], [x['status'] for x in separate['targets'].values()])
        self.assertGreater(separate['queries'], shared['queries'])
        self.assertGreater(separate['repeated_queries'], 0)

    def test_partial_zero_does_not_prove_source_inactivity(self):
        p, _, _ = self.case('insufficient_evidence', 2)
        r = self.run_case(p)
        self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')
        self.assertTrue(r['targets']['target-0']['gaps'])

    def test_missing_mapping_is_not_invented_from_matching_names(self):
        p, _, _ = self.case('insufficient_evidence', 0)
        r = self.run_case(p)
        self.assertEqual(r['targets']['target-0']['binding_status'], 'UNKNOWN')
        self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')

    def test_ambiguous_candidates_are_retained(self):
        p, _, _ = self.case(candidates=4, targets=1)
        for n in p['graph']['nodes']:
            if n['kind'] in ('Application', 'Device'):
                n['attrs']['namespace'] = p['task']['anchors']['namespace']
            if n['kind'] == 'ConsumerSession':
                n['attrs']['closed'] = None
        r = self.run_case(p)
        self.assertEqual(r['targets']['target-0']['binding_status'], 'AMBIGUOUS')
        self.assertEqual(len(r['targets']['target-0']['bindings']), 4)
        self.assertEqual(r['queries'], 0)

    def test_cross_scope_edge_cannot_repair_a_missing_mapping(self):
        p, _, _ = self.case('insufficient_evidence', 0, candidates=1, targets=1)
        channel = next(n for n in p['graph']['nodes'] if n['kind'] == 'DataChannel')
        device = next(n for n in p['graph']['nodes'] if n['kind'] == 'Device')
        device['scope'] = 'different-scope'
        p['graph']['edges'].append({'scope': p['task']['scope'], 'start': channel['id'], 'end': device['id'], 'type': 'FOR_DEVICE'})
        self.assertEqual(self.run_case(p)['targets']['target-0']['binding_status'], 'UNKNOWN')

    def test_failure_and_unavailable_are_not_complete_empty_observations(self):
        p, _, _ = self.case(targets=1)
        for key, value in p['backend'].items():
            if key.startswith(('source/', 'source_summary/')):
                value['execution'] = 'failed'
                value['data'] = {}
        self.assertEqual(self.run_case(p)['targets']['target-0']['status'], 'UNKNOWN')

    def test_request_window_and_version_are_validated(self):
        for field, value in [('window', {'start': 30., 'end': 40.}), ('version', 'new-version')]:
            p, _, _ = self.case(targets=1)
            p['task'][field] = value
            r = self.run_case(p)
            self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')
            self.assertTrue(all(x['observation']['execution'] == 'unavailable' for x in r['trace']))

    def test_request_identity_includes_subject_scope_window_and_version(self):
        p, _, _ = self.case(targets=2)
        ctx = graph_bind(p['graph'], p['task'], p['task']['targets'][0])[0]
        replay = Replay(p['backend'], p['task'])
        first = replay.identity('source', ctx)
        for field in ('scope', 'version', 'window'):
            changed = copy.deepcopy(p['task'])
            changed[field] = {'start': 0, 'end': 1} if field == 'window' else 'changed'
            self.assertNotEqual(first, Replay(p['backend'], changed).identity('source', ctx))

    def test_zero_budget_does_not_call_a_tool(self):
        p, _, _ = self.case(targets=1)
        r = self.run_case(p, budget=0)
        self.assertEqual(r['queries'], 0)
        self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')

    def test_sop_node_edge_order_and_opaque_id_renaming(self):
        p, _, _ = self.case('content_violation', 2)
        original = self.run_case(p)
        rng = random.Random(119)
        mapping = {n['id']: f'renamed-{rng.getrandbits(100):025x}' for n in p['graph']['nodes']}
        def rename(value):
            if isinstance(value, dict):
                return {rename(k): rename(v) for k, v in value.items()}
            if isinstance(value, list):
                return [rename(x) for x in value]
            if isinstance(value, str):
                if value in mapping:
                    return mapping[value]
                if '/' in value:
                    prefix, suffix = value.split('/', 1)
                    return prefix + '/' + mapping.get(suffix, suffix)
            return value
        changed = rename(p)
        rng.shuffle(changed['graph']['nodes'])
        rng.shuffle(changed['graph']['edges'])
        sops = catalog()
        rng.shuffle(sops)
        again = run(changed, sops, 'adaptive', 64)
        self.assertEqual([x['status'] for x in original['targets'].values()], [x['status'] for x in again['targets'].values()])
        self.assertEqual(original['queries'], again['queries'])

    def test_no_gold_reads_in_runtime(self):
        p, _, _ = self.case(targets=1)
        from pathlib import Path
        original = Path.read_text
        def guarded(path, *args, **kwargs):
            if path.name in ('gold.json', 'index.json'):
                raise AssertionError('runtime read hidden reference')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', guarded):
            self.assertEqual(self.run_case(p)['targets']['target-0']['status'], 'OBSERVED_PASS')

    def test_partial_or_unknown_effective_contract_is_not_content_violation(self):
        p, _, _ = self.case('content_violation', 0, targets=1)
        for k, v in p['backend'].items():
            if k.startswith(('session/', 'discovery/')):
                v['data']['effective_attested'] = False
        self.assertEqual(self.run_case(p)['targets']['target-0']['status'], 'UNKNOWN')

    def test_registry_error_alone_does_not_prove_delivery_failure(self):
        p, _, _ = self.case('control_error_with_reception', 0, targets=1)
        for k, v in p['backend'].items():
            if k.startswith('ws/'):
                v['execution'] = 'unavailable'
        self.assertEqual(self.run_case(p)['targets']['target-0']['status'], 'UNKNOWN')

    def test_future_source_witness_cannot_validate_earlier_reception(self):
        p, _, _ = self.case(targets=1)
        for key, record in p['backend'].items():
            if key.startswith('source/'):
                for e in record['data']['events']:
                    e['t'] = 30.
        self.assertNotEqual(self.run_case(p)['targets']['target-0']['status'], 'OBSERVED_PASS')

    def test_independent_proof_checker_accepts_mechanisms_and_rejects_forgery(self):
        for family in FAMILIES:
            for layout in (0, 1, 2, 3):
                p, _, _ = self.case(family, layout, targets=1)
                r = self.run_case(p)
                answer = r['targets']['target-0']
                self.assertTrue(supported(answer, r['trace'], p['task']['targets'][0], p['task']), (family, layout))
                if answer['status'] != 'UNKNOWN':
                    forged = copy.deepcopy(answer)
                    forged['evidence_refs'] = ['invented-evidence']
                    self.assertFalse(supported(forged, r['trace'], p['task']['targets'][0], p['task']))

    def test_wrong_observation_point_is_rejected(self):
        p, _, _ = self.case('source_inactive', 0, targets=1)
        for key, value in p['backend'].items():
            if key.startswith(('source/', 'source_summary/')):
                value['observation_point'] = 'client_ws'
        self.assertEqual(self.run_case(p)['targets']['target-0']['status'], 'UNKNOWN')

    def test_sop_dependency_changes_what_can_execute(self):
        p, _, _ = self.case(targets=1)
        sops = catalog()[:8]
        for sop in sops:
            for step in sop['steps']:
                if step['tool'] == 'source':
                    step['requires'] = ['never_available']
        r = run(p, sops, 'adaptive', 64)
        self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')
        self.assertFalse(any(x['request']['tool'] == 'source' for x in r['trace']))

    def test_declared_branch_controls_followup_check(self):
        p, _, _ = self.case(targets=1)
        # Isolate continuity with a source that cannot be read: a complete client
        # observation still closes the goal; removing its early-stop branch and
        # conditional skip makes the extra stream query observable in full_sop.
        sops = catalog()[:8]
        baseline = run(p, sops, 'full_sop', 64)
        for sop in sops:
            if sop['goal'] == 'continuity':
                sop['branches'] = []
        changed = run(p, sops, 'full_sop', 64)
        self.assertFalse(any(x['request']['tool'] == 'stream' for x in baseline['trace']))
        self.assertTrue(any(x['request']['tool'] == 'stream' for x in changed['trace']))

    def test_field_policy_branch_requires_actual_policy_evidence(self):
        p, _, _ = self.case(targets=1)
        for key, record in p['backend'].items():
            if key.startswith('rule/'):
                record['data']['has_exclusions'] = True
        r = self.run_case(p)
        self.assertEqual(r['targets']['target-0']['status'], 'OBSERVED_PASS')
        self.assertTrue(any(x['request']['tool'] == 'field_policy' for x in r['trace']))

    def test_budget_only_unknown_cannot_pass_the_proof_checker(self):
        p, _, _ = self.case(targets=1)
        for budget in (0, 1):
            r = self.run_case(p, budget=budget)
            self.assertFalse(supported(r['targets']['target-0'], r['trace'], p['task']['targets'][0], p['task']))

    def test_failed_summary_and_mismatched_aggregate_use_raw_alternative(self):
        for mutation in ('unavailable', 'wrong_window'):
            p, _, _ = self.case('source_inactive', 0, targets=1)
            for key, rec in p['backend'].items():
                if key.startswith('source_summary/'):
                    if mutation == 'unavailable':
                        rec['execution'] = 'unavailable'
                    else:
                        rec['data']['exact_window'] = False
            r = self.run_case(p)
            self.assertEqual(r['targets']['target-0']['status'], 'SOURCE_INACTIVE')
            self.assertTrue(any(t['request']['tool'] == 'source' for t in r['trace']))

    def test_conflicting_effective_version_cannot_validate_content(self):
        p, _, _ = self.case('content_violation', 0, targets=1)
        for key, rec in p['backend'].items():
            if key.startswith('session/'):
                rec['data']['version_conflict'] = True
        r = self.run_case(p)
        self.assertEqual(r['targets']['target-0']['status'], 'UNKNOWN')

    def test_partial_source_cannot_attest_complete_merged_stream(self):
        p, _, _ = self.case('insufficient_evidence', 2, targets=4)
        rows = [r for k, r in p['backend'].items() if k.startswith('stream/')]
        self.assertTrue(any(not r['data']['complete'] and not r['coverage']['complete'] for r in rows))

    def test_channel_identity_conflict_is_rejected_by_both_binders(self):
        p, _, _ = self.case(candidates=1, targets=1)
        for n in p['graph']['nodes']:
            if n['kind'] == 'DataChannel':
                n['attrs']['topic'] = 'different-topic'
        sql = SQLBinder(p['graph'])
        try:
            self.assertEqual(graph_bind(p['graph'], p['task'], p['task']['targets'][0]), [])
            self.assertEqual(sql.bind(p['task'], p['task']['targets'][0]), [])
        finally:
            sql.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
