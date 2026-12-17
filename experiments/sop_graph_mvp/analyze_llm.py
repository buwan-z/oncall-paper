"""Summarize saved real usage; no model calls and no token estimation."""
from __future__ import annotations
import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, default=ROOT / 'results/llm_run.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'results/llm_summary.json')
    args = parser.parse_args()
    data = json.loads(args.input.read_text())
    gold = {g['id']: g for g in json.loads((ROOT / 'fixtures/gold.json').read_text())}
    common = set(data['react_tasks'])

    def summarize(records, rows):
        usage = [r['usage'] for r in records if isinstance(r.get('usage'), dict)]
        matches = 0
        for row in rows:
            parsed = row['result'].get('llm_final', {}).get('parsed')
            matches += isinstance(parsed, dict) and parsed.get('status') == gold[row['task_id']]['expected']
        return {
            'tasks': len(rows), 'label_matches': matches, 'model_requests': len(records),
            'failed_requests': sum(bool(r.get('error')) for r in records),
            'missing_usage_requests': len(records) - len(usage),
            'prompt_tokens': sum(u.get('prompt_tokens', 0) for u in usage),
            'completion_tokens': sum(u.get('completion_tokens', 0) for u in usage),
            'total_tokens': sum(u.get('total_tokens', 0) for u in usage),
            'reasoning_tokens_subset': sum(u.get('completion_tokens_details', {}).get('reasoning_tokens', 0) for u in usage),
            'prompt_cache_hit_tokens_subset': sum(u.get('prompt_cache_hit_tokens', 0) for u in usage),
            'request_latency_sum_seconds': sum(r['latency'] for r in records),
            'leaf_calls': sum(r['result']['leaf_calls'] for r in rows),
            'relative_leaf_cost': sum(r['result']['leaf_cost'] for r in rows),
        }

    methods = sorted({r['result']['method'] for r in data['results']})
    groups, matched = {}, {}
    for method in methods:
        records = [r for r in data['model_records'] if
                   ('llm_react' if '/react/' in r['tag'] else r['tag'].split('/')[1]) == method]
        rows = [r for r in data['results'] if r['result']['method'] == method]
        groups[method] = summarize(records, rows)
        matched[method] = summarize([r for r in records if r['tag'].split('/')[0] in common],
                                    [r for r in rows if r['task_id'] in common])
    errors = [r for r in data['model_records'] if r.get('error')]
    output = {
        'scope': 'one ordered run on development examples; label match is not explanation correctness',
        'wall_seconds': data['wall_seconds'],
        'formal_requests': len(data['model_records']),
        'formal_total_tokens': sum(r['usage'].get('total_tokens', 0) for r in data['model_records'] if r.get('usage')),
        'separate_preflight': {'requests': 1, 'prompt_tokens': 62, 'completion_tokens': 20, 'total_tokens': 82},
        'all_available_tasks_by_method': groups,
        'common_task_ids': sorted(common),
        'common_tasks_by_method': matched,
        'failed_requests_by_finish_reason': dict(Counter(r.get('finish_reason') for r in errors)),
        'failed_tags': [r['tag'] for r in errors],
        'notes': ['All failures count; no retries or answer selection.',
                  'Reasoning/cache are subsets and are not added again to total_tokens.',
                  'Reference tool coverage is not semantic evidence sufficiency.',
                  'Source-vs-client timing confusion in two matching M06 labels is separately audited.'],
    }
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
