"""Offline protocol checks, not model benchmark observations."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import ROOT, environment, load
from run_llm import public_graph, react_run


class OfflineActions:
    def __init__(self):
        self.messages = []

    def complete(self, messages, tag):
        self.messages.append(copy.deepcopy(messages))
        if len(self.messages) == 1:
            binding = json.loads(messages[1]['content'])['candidate_bindings'][0]['binding_id']
            answer = {'action': 'tool', 'tool': 'ws', 'binding_id': binding}
        else:
            answer = {'action': 'finish', 'status': 'UNKNOWN', 'localization': 'UNKNOWN'}
        return {'parsed': answer, 'content': json.dumps(answer), 'error': None, 'usage': None}


class ProtocolTests(unittest.TestCase):
    def test_react_can_query_ws_without_sop_session_step(self):
        graph, data, sops = environment()
        task = load(ROOT / 'fixtures/tasks.json')[0]['public']
        offline = OfflineActions()
        with patch('run_llm.Planner', side_effect=AssertionError('ReAct must not call the proposed planner')):
            result = react_run(offline, task, graph, data, sops, 'offline-protocol-test')
        self.assertEqual([c['tool'] for c in result['tool_trace']], ['ground', 'ws'])
        self.assertEqual(result['model_attempts'], 2)
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertEqual(result['leaf_calls'], 2)

    def test_public_graph_stays_in_safe_target_scope(self):
        graph, _, _ = environment()
        for wrapper in load(ROOT / 'fixtures/tasks.json'):
            if not wrapper['llm_safe']:
                continue
            task = wrapper['public']
            public = public_graph(graph, task)
            self.assertTrue(all(n['scope'] == task['scope'] for n in public['nodes']))
            self.assertTrue(all(e['scope'] == task['scope'] for e in public['edges']))
            serialized = json.dumps(public)
            for forbidden in ['source_path', 'source_manifest', 'run02', 'run03', 'run04',
                              'synthetic_config_uncertainty', '/home/buwan/', 'registry503']:
                self.assertNotIn(forbidden, serialized)


if __name__ == '__main__':
    unittest.main()
