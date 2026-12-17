"""Reference and proof scoring; runner and methods never import this module."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

from common import ROOT, KEYS, load, dump, digest
from support import supported


def binding_matches(answer, reference):
    if answer['binding_status'] != reference['binding_status']:
        return False
    if reference['binding_status'] == 'RESOLVED':
        return {digest(x) for x in answer['bindings']} == {digest(x) for x in reference['bindings']}
    # Partial paths must still use the prescribed object's nonmissing identities.
    return bool(answer.get('gaps')) and all(any(all(v is None or v == allowed[k] for k, v in row.items())
                                                for allowed in reference['bindings']) for row in answer['bindings'])


def score_row(row, public, reference):
    result = row['result']
    details = []
    for target in public['task']['targets']:
        tid = target['id']
        answer, expected = result['targets'][tid], reference['targets'][tid]
        proof = supported(answer, result['trace'], target, public['task'])
        binding = binding_matches(answer, expected)
        label = answer['status'] == expected['label']
        details.append({'target': tid, 'expected': expected['label'], 'actual': answer['status'],
                        'binding_correct': binding, 'label_match': label, 'proof_valid': proof,
                        'supported_correct': label and binding and proof,
                        'wrong_certainty': answer['status'] != 'UNKNOWN' and not (label and binding and proof),
                        'unknown_expected': expected['label'] == 'UNKNOWN',
                        'unknown_correct': expected['label'] == 'UNKNOWN' and label and binding and proof,
                        'determinate_expected': expected['label'] != 'UNKNOWN',
                        'determinate_correct': expected['label'] != 'UNKNOWN' and label and binding and proof,
                        'first_sufficient_query': answer['first_sufficient_query']})
    allowed = {v for target in reference['targets'].values() for b in target['bindings'] for v in b.values()}
    bad_queries = sum(t['request']['subject'] not in allowed for t in result['trace'])
    values = {'runs': 1, 'tasks_correct': all(t['supported_correct'] for t in details),
              'targets': len(details), 'targets_correct': sum(t['supported_correct'] for t in details),
              'labels_correct': sum(t['label_match'] for t in details),
              'binding_correct': sum(t['binding_correct'] for t in details),
              'wrong_certainty': sum(t['wrong_certainty'] for t in details),
              'proof_invalid': sum(not t['proof_valid'] for t in details),
              'unknown_expected': sum(t['unknown_expected'] for t in details),
              'unknown_correct': sum(t['unknown_correct'] for t in details),
              'determinate_expected': sum(t['determinate_expected'] for t in details),
              'determinate_correct': sum(t['determinate_correct'] for t in details),
              'queries': result['queries'], 'relative_cost': result['relative_cost'],
              'response_bytes': result['response_bytes'], 'repeated_queries': result['repeated_queries'],
              'request_reuse_count': result['request_reuse_count'], 'outside_target_queries': bad_queries,
              'budget_exhausted': result['stop_reason'] == 'budget_exhausted',
              'binding_prepare_seconds': result['binding_prepare_seconds'],
              'offline_execution_seconds': result['offline_execution_seconds'],
              'first_sufficient_count': sum(t['first_sufficient_query'] is not None for t in details),
              'first_sufficient_query_sum': sum(t['first_sufficient_query'] or 0 for t in details)}
    values['successful_task_queries'] = result['queries'] if values['tasks_correct'] else 0
    return values, details


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output-prefix', type=Path, required=True)
    args = parser.parse_args()
    public = load(ROOT/'fixtures/public_cases.json')
    gold = load(ROOT/'fixtures/gold.json')
    index = load(ROOT/'fixtures/index.json')
    groups, paired, examples = {}, {}, []
    prefix = args.output_prefix
    prefix.parent.mkdir(parents=True, exist_ok=True)
    rows_count = 0
    with gzip.open(args.input, 'rt', encoding='utf-8') as stream, gzip.open(str(prefix)+'_details.jsonl.gz', 'wt', encoding='utf-8') as out:
        for line in stream:
            row = json.loads(line)
            cid, meta = row['case_id'], index[row['case_id']]
            if row['public_input_digest'] != digest(public[cid]):
                raise ValueError('Public input does not match saved execution')
            values, details = score_row(row, public[cid], gold[cid])
            base = {k: row[k] for k in ('split', 'library', 'budget', 'method')}
            for dimension, value in [('all', 'all'), ('family', meta['family']),
                                     ('candidates', meta['candidates']), ('targets', meta['targets'])]:
                attrs = dict(base, dimension=dimension, dimension_value=value)
                key = json.dumps(attrs, sort_keys=True)
                group = groups.setdefault(key, {'settings': attrs, 'totals': defaultdict(float)})
                for name, number in values.items():
                    group['totals'][name] += number
            record = dict(case_id=cid, **base, metrics=values, targets=details)
            out.write(json.dumps(record, ensure_ascii=False, separators=(',', ':'))+'\n')
            paired[(cid, row['library'], row['budget'], row['method'])] = values
            if not values['tasks_correct'] and len(examples) < 48 and not any(
                    x['method'] == row['method'] and x['family'] == meta['family'] and x['budget'] == row['budget'] for x in examples):
                examples.append(dict(record, family=meta['family'], stop_reason=row['result']['stop_reason'],
                                     investigation=row['result']['targets']))
            rows_count += 1
    comparisons = defaultdict(lambda: defaultdict(float))
    for (cid, library, budget, method), adaptive in paired.items():
        if method != 'adaptive':
            continue
        baseline = paired.get((cid, library, budget, 'rule_graph'))
        if baseline:
            g = comparisons[f'{library}/{budget}']
            g['paired_tasks'] += 1
            g['adaptive_task_correct'] += adaptive['tasks_correct']
            g['rule_task_correct'] += baseline['tasks_correct']
            g['adaptive_queries_all'] += adaptive['queries']
            g['rule_queries_all'] += baseline['queries']
            if adaptive['tasks_correct'] and baseline['tasks_correct']:
                g['both_successful_tasks'] += 1
                g['adaptive_queries_both_successful'] += adaptive['queries']
                g['rule_queries_both_successful'] += baseline['queries']
    growth = defaultdict(lambda: defaultdict(float))
    for (cid, library, budget, method), small in paired.items():
        if library != 8:
            continue
        large = paired.get((cid, 24, budget, method))
        if large:
            g = growth[f'{method}/{budget}']
            g['paired_tasks'] += 1
            g['query_delta_24_minus_8'] += large['queries']-small['queries']
            g['correct_delta_24_minus_8'] += large['tasks_correct']-small['tasks_correct']
    output = {'input': args.input.name, 'rows': rows_count,
              'scope': 'same-generator synthetic mechanism tasks; correlation groups are not independent incidents',
              'groups': list(groups.values()), 'adaptive_vs_rule_paired': dict(comparisons),
              'catalog_growth_paired': dict(growth)}
    dump(str(prefix)+'_score.json', output)
    dump(str(prefix)+'_failures.json', examples)
    with Path(str(prefix)+'_summary.csv').open('w', newline='') as stream:
        names = list(output['groups'][0]['settings']) + list(output['groups'][0]['totals'])
        writer = csv.DictWriter(stream, fieldnames=names)
        writer.writeheader()
        for group in output['groups']:
            writer.writerow(dict(group['settings'], **group['totals']))
    print(json.dumps({'rows': rows_count, 'groups': len(groups), 'failure_examples': len(examples),
                      'prefix': str(prefix)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
