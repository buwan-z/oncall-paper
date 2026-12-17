"""Audit saved requests and usage against the reviewed schedule; no networking."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    run = json.loads((ROOT/'results/model_run.json').read_text())
    preview = json.loads((ROOT/'results/prompt_preview.json').read_text())
    plan = json.loads((ROOT/'fixtures/schedule.json').read_text())
    prompts = {(r['task_id'], r['arm']): r['messages'] for r in preview['unique_prompts']}
    rows, records = run['rows'], run['model_records']
    assert len(rows) == len(records) <= 48
    assert [r['request_index'] for r in records] == list(range(1, len(records)+1))
    assert [dict(task_id=r['task_id'], arm=r['arm'], repeat=r['repeat']) for r in rows] == plan[:len(rows)]
    usage_checks = 0
    for row, record in zip(rows, records):
        assert record['messages'] == prompts[(row['task_id'], row['arm'])]
        assert record['tag'] == f'{row["task_id"]}/{row["arm"]}/repeat-{row["repeat"]}'
        assert record['request_parameters']['max_tokens'] == 2400
        assert record['request_parameters']['temperature'] == 0
        text = json.dumps(record['messages'], ensure_ascii=False)
        for forbidden in ['/home/buwan/', 'Bearer ', 'source_manifest', 'source_path',
                          'run02', 'run03', 'run04', 'registry503', 'scope-99009ab4c147']:
            assert forbidden not in text, (record['tag'], forbidden)
        content = json.loads(record['messages'][1]['content'])
        target_scope = content['task']['scope']
        observations = content.get('evidence_records', []) + content.get('evidence_cards', [])
        assert all(o['scope'] == target_scope for o in observations)
        for observation in observations:
            if 'payload' in observation:
                assert observation['payload'].get('scope', target_scope) == target_scope
                assert 'claims' not in observation['payload'] and 'derived_status' not in observation['payload']
        usage = record.get('usage')
        if usage:
            assert usage['prompt_tokens'] + usage['completion_tokens'] == usage['total_tokens']
            assert usage['completion_tokens'] <= 2400
            assert usage.get('completion_tokens_details', {}).get('reasoning_tokens', 0) <= usage['completion_tokens']
            assert usage.get('prompt_cache_hit_tokens', 0) <= usage['prompt_tokens']
            usage_checks += 1
    for name, digest in run['input_hashes'].items():
        assert hashlib.sha256((ROOT/'fixtures'/name).read_bytes()).hexdigest() == digest
    old = ROOT.parent/'sop_graph_mvp'
    manifest = json.loads((old/'MANIFEST.json').read_text())
    assert all(hashlib.sha256((old/e['path']).read_bytes()).hexdigest() == e['sha256'] for e in manifest['files'])
    output = {'requests_audited': len(records), 'complete_frozen_schedule': len(records)==48,
              'runtime_prompts_match_reviewed_preview': True, 'usage_arithmetic_checks': usage_checks,
              'missing_usage_requests': len(records)-usage_checks, 'scope_and_source_exclusion_checks': 'passed',
              'request_limit': 48, 'max_output_tokens_each': 2400, 'automatic_retries': 0,
              'original_frozen_mvp_unchanged': True,
              'limitation': 'Structural audit by primary agent; natural-language support requires separate reading.'}
    (ROOT/'results/audit.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(output, ensure_ascii=False))


if __name__ == '__main__':
    main()
