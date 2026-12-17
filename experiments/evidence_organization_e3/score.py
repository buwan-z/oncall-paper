"""Score values and typed citation support separately from free-text explanation."""
from __future__ import annotations
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from materials import lookup_in_prompt

ROOT = Path(__file__).resolve().parent


def equal_value(value, expected):
    if isinstance(expected, bool):
        return isinstance(value, bool) and value == expected
    if isinstance(expected, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and abs(value-expected) < 1e-5
    if isinstance(expected, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value) and set(value) == set(expected)
    return value == expected


def citation_support(reference, slot, expectation, messages):
    """Do not equate existing evidence IDs with semantic support."""
    try:
        actual = lookup_in_prompt(messages, reference)
    except (ValueError, KeyError, IndexError, TypeError):
        return False, False
    # A canonical reference or visible ancestor contains the complete required fact.
    if any(r == reference or r.startswith(reference.rstrip('/') + '/') for r in expectation['refs']):
        return True, True
    # Narrow citations can support some facts, but not a maximum over a timeline.
    parents = [r for r in expectation['refs'] if reference.startswith(r + '/')]
    if not parents:
        return True, False
    expected = expectation['value']
    if slot == 'registry_503_observed':
        support = actual == 503 or isinstance(actual, dict) and actual.get('status') == 503
    elif slot == 'target_sample_state':
        support = actual == expected or isinstance(actual, dict) and actual.get('device_status') == expected
    elif slot == 'observed_fields':
        message = actual.get('device_msg', actual) if isinstance(actual, dict) else None
        support = isinstance(message, dict) and set(message) == set(expected)
    else:
        support = False
    return True, bool(support)


def score_record(record, reference):
    parsed = record.get('parsed')
    valid = not record.get('error') and isinstance(parsed, dict) and isinstance(parsed.get('facts'), list)
    if not valid:
        parsed = {}
    facts = parsed.get('facts', [])
    expected = reference['facts']
    details, malformed = [], False
    for slot, target in expected.items():
        matches = [f for f in facts if isinstance(f, dict) and f.get('slot') == slot]
        unique = len(matches) == 1
        fact = matches[0] if unique else {}
        value_ok = unique and equal_value(fact.get('value'), target['value'])
        refs = fact.get('evidence_refs', [])
        refs_ok = isinstance(refs, list) and bool(refs) and all(isinstance(r, str) for r in refs)
        checks = [citation_support(r, slot, target, record['messages']) for r in refs] if refs_ok else []
        all_visible = bool(checks) and all(c[0] for c in checks)
        all_support = bool(checks) and all(c[1] for c in checks)
        details.append({'slot': slot, 'value': fact.get('value'), 'expected': target['value'],
                        'value_correct': value_ok, 'references_visible': all_visible,
                        'references_support_slot': all_support, 'evidence_refs': refs,
                        'supported_fact': value_ok and all_visible and all_support})
    if len(facts) != len(expected) or any(not isinstance(f, dict) or f.get('slot') not in expected for f in facts):
        malformed = True
    label = parsed.get('status')
    label_ok = valid and label == reference['status']
    source_confusion = any(d['slot'] in ('source_max_gap_seconds','client_max_gap_seconds')
                           and (not d['value_correct'] or not d['references_support_slot']) for d in details)
    return {'valid_structured_output': bool(valid and not malformed), 'status': label,
            'label_match': bool(label_ok), 'facts': details,
            'supported_structured_answer': bool(label_ok and not malformed and all(d['supported_fact'] for d in details)),
            'wrong_certainty': bool(valid and reference['status']=='UNKNOWN' and label not in (None, 'UNKNOWN')),
            'unnecessary_unknown': bool(valid and reference['status']!='UNKNOWN' and label=='UNKNOWN'),
            'timing_fact_or_reference_error': source_confusion if any('gap_seconds' in s for s in expected) else False,
            'free_text_semantics': 'not automatically scored'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, default=ROOT/'results/model_run.json')
    parser.add_argument('--output', type=Path, default=ROOT/'results/score.json')
    args = parser.parse_args()
    run = json.loads(args.input.read_text())
    gold = json.loads((ROOT/'fixtures/gold.json').read_text())
    records = {r['request_index']: r for r in run['model_records']}
    groups, details = defaultdict(lambda: defaultdict(float)), []
    for row in run['rows']:
        record = records[row['request_index']]
        result = score_record(record, gold[row['task_id']])
        detail = dict(row, **result, error=record['error'], finish_reason=record['finish_reason'])
        details.append(detail)
        group = groups[row['arm']]
        values = {'answers': 1, 'valid_structured_output': result['valid_structured_output'],
                  'label_match': result['label_match'], 'supported_structured_answer': result['supported_structured_answer'],
                  'facts_expected': len(result['facts']), 'facts_value_correct': sum(f['value_correct'] for f in result['facts']),
                  'facts_supported': sum(f['supported_fact'] for f in result['facts']),
                  'wrong_certainty': result['wrong_certainty'], 'unnecessary_unknown': result['unnecessary_unknown'],
                  'failed_requests': bool(record['error']), 'missing_usage': record['usage'] is None,
                  'latency_seconds': record['latency']}
        for key, value in values.items():
            group[key] += value
        if record['usage']:
            for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                group[key] += record['usage'].get(key, 0)
            group['cached_prompt_tokens_subset'] += record['usage'].get('prompt_cache_hit_tokens', 0)
    output = {'metric_scope': 'structured facts and citations, not full natural-language correctness',
              'case_groups': 3, 'tasks': 6, 'repeats_per_condition': 2,
              'summary': dict(groups), 'details': details}
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(output['summary'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
