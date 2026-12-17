"""Audit saved prompts, request accounting and graph scopes without networking."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    tasks = {t['id']: t for t in json.loads((ROOT / 'fixtures/tasks.json').read_text())}
    graph = json.loads((ROOT / 'graph/business_graph.json').read_text())
    nodes = {n['id']: n for n in graph['nodes']}
    assert len(nodes) == len(graph['nodes'])
    assert all(nodes[e['start']]['scope'] == nodes[e['end']]['scope'] == e['scope'] for e in graph['edges'])
    data = json.loads((ROOT / 'results/llm_run.json').read_text())
    records = data['model_records']
    assert len(records) <= 46
    assert [r['request_index'] for r in records] == list(range(1, len(records) + 1))
    tool_payloads = 0
    for record in records:
        task_id = record['tag'].split('/')[0]
        assert tasks[task_id]['llm_safe']
        scope = tasks[task_id]['public']['scope']
        text = json.dumps(record['messages'], ensure_ascii=False)
        for forbidden in ['/home/buwan/', 'source_manifest', 'source_path',
                          'run02', 'run03', 'run04', 'synthetic_config_uncertainty',
                          'registry503', 'Bearer ', tasks['M09']['public']['scope']]:
            assert forbidden not in text, (record['tag'], forbidden)
        initial = json.loads(record['messages'][1]['content'])
        assert initial['task']['scope'] == scope
        assert 'id' not in initial['task']
        assert all(n['scope'] == scope for n in initial['graph']['nodes'])
        assert all(e['scope'] == scope for e in initial['graph']['edges'])
        for message in record['messages']:
            if message['role'] != 'user':
                continue
            try:
                payload = json.loads(message['content'])
            except json.JSONDecodeError:
                continue
            observations = payload.get('tool_observations', [])
            if 'tool_result' in payload:
                observations = observations + [{'payload': payload['tool_result']}]
            for observation in observations:
                result = observation['payload']
                assert result.get('scope', scope) == scope
                assert 'claims' not in result and 'derived_status' not in result
                tool_payloads += 1
        usage = record['usage']
        assert usage is not None
        assert usage['prompt_tokens'] + usage['completion_tokens'] == usage['total_tokens']
        assert usage['completion_tokens'] <= 900
        assert usage.get('completion_tokens_details', {}).get('reasoning_tokens', 0) <= usage['completion_tokens']
        assert usage.get('prompt_cache_hit_tokens', 0) <= usage['prompt_tokens']
    result = {
        'graph_nodes': len(nodes), 'graph_edges': len(graph['edges']), 'cross_scope_edges': 0,
        'requests_audited': len(records), 'repeated_prompt_tool_payloads_audited': tool_payloads,
        'scope_and_forbidden_source_checks': 'passed',
        'request_budget_and_usage_arithmetic': 'passed',
        'caveat': 'Structural audit; independent targeted semantic review is in REVIEW.md, not a blind semantic benchmark.',
    }
    (ROOT / 'results/audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
