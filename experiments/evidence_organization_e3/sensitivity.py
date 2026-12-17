"""Post-hoc citation-path sensitivity. Never edits recorded model outputs or primary scores."""
import json
from collections import defaultdict
from pathlib import Path

from materials import lookup_in_prompt
from score import citation_support, equal_value

ROOT = Path(__file__).resolve().parent


def normalize_ref(ref, messages):
    try:
        lookup_in_prompt(messages, ref)
        return ref, False, True
    except (KeyError, ValueError, IndexError, TypeError):
        pass
    if isinstance(ref, str) and '#/payload/' in ref:
        alternate = ref.replace('#/payload/', '#/', 1)
        try:
            lookup_in_prompt(messages, alternate)
            return alternate, True, True
        except (KeyError, ValueError, IndexError, TypeError):
            pass
    return ref, False, False


def main():
    run = json.loads((ROOT/'results/model_run.json').read_text())
    gold = json.loads((ROOT/'fixtures/gold.json').read_text())
    records = {r['request_index']: r for r in run['model_records']}
    groups, details = defaultdict(lambda: defaultdict(int)), []
    for row in run['rows']:
        record = records[row['request_index']]
        parsed = record['parsed'] if isinstance(record['parsed'], dict) and not record['error'] else {}
        facts = parsed.get('facts', []) if isinstance(parsed.get('facts', []), list) else []
        label_ok = parsed.get('status') == gold[row['task_id']]['status']
        results = []
        for slot, target in gold[row['task_id']]['facts'].items():
            matches = [f for f in facts if isinstance(f, dict) and f.get('slot') == slot]
            fact = matches[0] if len(matches) == 1 else {}
            refs = fact.get('evidence_refs', [])
            normalized = [normalize_ref(r, record['messages']) for r in refs] if isinstance(refs, list) else []
            supporting = [citation_support(ref, slot, target, record['messages'])[1] if visible else False
                          for ref, _, visible in normalized]
            results.append({'slot': slot, 'value_correct': equal_value(fact.get('value'), target['value']),
                            'all_references_visible': bool(normalized) and all(t[2] for t in normalized),
                            'at_least_one_approved_support_ref': any(supporting),
                            'normalized_payload_prefix_count': sum(t[1] for t in normalized),
                            'normalized_refs': [t[0] for t in normalized]})
        all_values = bool(results) and all(f['value_correct'] for f in results)
        citations = all(f['all_references_visible'] and f['at_least_one_approved_support_ref'] for f in results)
        details.append(dict(row, label_and_all_values=label_ok and all_values,
                            lenient_reference_coverage=label_ok and all_values and citations, facts=results))
        group = groups[row['arm']]
        group['answers'] += 1
        group['label_and_all_values'] += bool(label_ok and all_values)
        group['lenient_reference_coverage'] += bool(label_ok and all_values and citations)
        group['normalized_payload_prefix_count'] += sum(f['normalized_payload_prefix_count'] for f in results)
    output = {'post_hoc': True, 'reason': 'Distinguish payload-relative pointer conventions and extra corroborating references from factual errors.',
              'not_a_full_semantic_support_metric': True, 'summary': dict(groups), 'details': details}
    (ROOT/'results/citation_sensitivity.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(output['summary'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
