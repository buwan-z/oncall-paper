"""Hand-authored edge cases plus metamorphic checks; no API or production calls."""
import copy
import json
import random
import unittest

from binders import ConstrainedGraph, FrozenMVP, RelationalSQL
from build_cases import ROOT


def hand_fixture():
    # This fixture is independent of the synthetic case generator.
    definitions = [
        ('a', 'Application', 'client', {}),
        ('r', 'SubscriptionRule', 'sub', {'device_name': 'sensor', 'device_topic': 'tick'}),
        ('c', 'DataChannel', 'channel', {'device_name': 'sensor', 'device_topic': 'tick'}),
        ('d', 'Device', 'sensor', {'namespace': 'red'}),
        ('s', 'ConsumerSession', 'connection', {'opened_elapsed': 3, 'closed_elapsed': 9}),
        ('i', 'Instance', 'worker', {'role': 'consumer'}),
    ]
    nodes = [{'id': ident, 'kind': kind, 'name': name, 'attrs': attrs, 'scope': 'deployment'}
             for ident, kind, name, attrs in definitions]
    relations = [('a', 'r', 'HAS_RULE'), ('r', 'c', 'SELECTS'), ('c', 'd', 'FOR_DEVICE'),
                 ('a', 's', 'HAS_SESSION'), ('s', 'r', 'CAPTURES_RULE'), ('s', 'i', 'HANDLED_BY')]
    graph = {'nodes': nodes, 'edges': [{'start': a, 'end': b, 'type': relation, 'scope': 'deployment'}
                                      for a, b, relation in relations]}
    task = {'scope': 'deployment', 'anchors': {'app': 'client', 'device': 'sensor', 'topic': 'tick'},
            'window': {'start': 4, 'end': 8}}
    expected = {'application': 'a', 'rule': 'r', 'channel': 'c', 'device': 'd', 'session': 's',
                'consumer': 'i', 'window': {'start': 4, 'end': 8}}
    return graph, task, expected


def bind(factory, graph, task):
    instance = factory(graph)
    try:
        return instance.bind(task)
    finally:
        if hasattr(instance, 'close'):
            instance.close()


class BindingChecks(unittest.TestCase):
    strong = (ConstrainedGraph, RelationalSQL)

    def test_exact_device_identity(self):
        graph, task, expected = hand_fixture()
        task['anchors']['device'] = 'd'
        for factory in self.strong:
            result = bind(factory, graph, task)
            self.assertEqual(result['status'], 'RESOLVED')
            self.assertEqual(result['bindings'], [expected])

    def test_window_clips_to_observed_session(self):
        graph, task, expected = hand_fixture()
        task['window'] = {'start': 0, 'end': 12}
        expected['window'] = {'start': 3, 'end': 9}
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['bindings'], [expected])

    def test_no_session_before_open(self):
        graph, task, _ = hand_fixture()
        task['window'] = {'start': 0, 'end': 3}
        for factory in self.strong:
            result = bind(factory, graph, task)
            self.assertEqual(result['status'], 'UNKNOWN')
            self.assertEqual(result['bindings'], [])

    def test_explicit_instance_identity(self):
        graph, task, expected = hand_fixture()
        graph['nodes'].append({'id': 'j', 'kind': 'Instance', 'name': 'worker', 'attrs': {}, 'scope': 'deployment'})
        graph['edges'].append({'start': 's', 'end': 'j', 'type': 'HANDLED_BY', 'scope': 'deployment'})
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['status'], 'AMBIGUOUS')
            exact = copy.deepcopy(task)
            exact['anchors']['consumer_instance'] = 'i'
            self.assertEqual(bind(factory, graph, exact)['bindings'], [expected])

    def test_missing_consumer_is_not_a_live_endpoint(self):
        graph, task, _ = hand_fixture()
        graph['edges'] = [e for e in graph['edges'] if e['type'] != 'HANDLED_BY']
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['status'], 'UNKNOWN')

    def test_partial_candidate_blocks_false_certainty(self):
        graph, task, _ = hand_fixture()
        graph['nodes'].append({'id': 's2', 'kind': 'ConsumerSession', 'name': 'another',
                               'attrs': {'opened_elapsed': 3}, 'scope': 'deployment'})
        graph['edges'] += [dict(scope='deployment', start='a', end='s2', type='HAS_SESSION'),
                           dict(scope='deployment', start='s2', end='r', type='CAPTURES_RULE')]
        for factory in self.strong:
            result = bind(factory, graph, task)
            self.assertEqual(result['status'], 'UNKNOWN')
            self.assertEqual(len(result['bindings']), 1)
            self.assertTrue(result['gaps'])

    def test_inconsistent_device_identity_is_unknown(self):
        graph, task, _ = hand_fixture()
        next(n for n in graph['nodes'] if n['id'] == 'd')['name'] = 'different-sensor'
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['status'], 'UNKNOWN')
        # Retain the old version's observable failure as a regression witness.
        self.assertEqual(bind(FrozenMVP, graph, task)['status'], 'RESOLVED')

    def test_cross_scope_edge_cannot_satisfy_missing_mapping(self):
        graph, task, _ = hand_fixture()
        next(n for n in graph['nodes'] if n['id'] == 'i')['scope'] = 'other'
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['status'], 'UNKNOWN')

    def test_unknown_device_id_not_mapped_by_label_guess(self):
        graph, task, _ = hand_fixture()
        task['anchors']['device'] = 'nonexistent-id'
        for factory in self.strong:
            self.assertEqual(bind(factory, graph, task)['status'], 'UNKNOWN')

    def test_permutation_and_opaque_id_renaming(self):
        public = json.loads((ROOT / 'fixtures/public_cases.json').read_text())
        rng = random.Random(917)
        # Inspect one seed per family/size and all historical inputs; no gold is needed.
        index = json.loads((ROOT / 'fixtures/index.json').read_text())
        ids = [r['case_id'] for r in index if r['seed'] in (0, None)]
        for case_id in ids:
            original = public[case_id]
            changed = copy.deepcopy(original)
            mapping = {n['id']: f'opaque-{rng.getrandbits(100):025x}' for n in changed['graph']['nodes']}
            for n in changed['graph']['nodes']:
                n['id'] = mapping[n['id']]
            for e in changed['graph']['edges']:
                e['start'], e['end'] = mapping[e['start']], mapping[e['end']]
            for key, value in changed['task']['anchors'].items():
                changed['task']['anchors'][key] = mapping.get(value, value)
            rng.shuffle(changed['graph']['nodes'])
            rng.shuffle(changed['graph']['edges'])
            for factory in self.strong:
                before = bind(factory, original['graph'], original['task'])
                after = bind(factory, changed['graph'], changed['task'])
                remapped = [{k: mapping.get(v, v) if isinstance(v, str) else v for k, v in row.items()}
                            for row in before['bindings']]
                self.assertEqual(before['status'], after['status'], (case_id, factory.__name__))
                self.assertEqual({json.dumps(r, sort_keys=True) for r in remapped},
                                 {json.dumps(r, sort_keys=True) for r in after['bindings']})


if __name__ == '__main__':
    unittest.main(verbosity=2)
