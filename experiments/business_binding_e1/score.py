"""Score explicit reference candidates; no binding algorithm is used as an oracle."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def canonical(rows):
    return {json.dumps(r, sort_keys=True) for r in rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, default=ROOT / 'results/runs.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'results/score.json')
    args = parser.parse_args()
    gold = json.loads((ROOT / 'fixtures/gold.json').read_text())
    index = {r['case_id']: r for r in json.loads((ROOT / 'fixtures/index.json').read_text())}
    runs = json.loads(args.input.read_text())['results']
    details, groups = [], defaultdict(lambda: defaultdict(float))
    for row in runs:
        reference, meta, result = gold[row['case_id']], index[row['case_id']], row['result']
        status_match = result['status'] == reference['status']
        bindings_match = canonical(result['bindings']) == canonical(reference['bindings'])
        correct = status_match and bindings_match
        resolved = result['status'] == 'RESOLVED'
        unsupported = resolved and not correct
        physical = canonical(reference['physical_targets'])
        wrong = sum(json.dumps(dict(q['request'], window=q['window']), sort_keys=True) not in physical
                    for q in row['probe_trace'])
        detail = {'case_id': row['case_id'], 'method': row['method'], 'family': meta['family'],
                  'layout_count': meta['layout_count'], 'source_kind': meta['source_kind'],
                  'expected_status': reference['status'], 'status': result['status'],
                  'contract_correct': correct, 'status_correct': status_match,
                  'unsupported_resolution': unsupported, 'wrong_probe_count': wrong,
                  'probe_count': len(row['probe_trace']), 'candidate_count': len(result['bindings'])}
        details.append(detail)
        split = 'mechanical' if meta['source_kind'] == 'mechanical_generated' else 'historical'
        for group in [f'{split}/{row["method"]}', f'family/{meta["family"]}/{row["method"]}',
                      f'layout/{split}/{meta["layout_count"]}/{row["method"]}']:
            g = groups[group]
            for name, value in {'cases': 1, 'contract_correct': correct, 'status_correct': status_match,
                                'resolved_expected': reference['status'] == 'RESOLVED',
                                'resolved_correct': reference['status'] == 'RESOLVED' and correct,
                                'ambiguous_expected': reference['status'] == 'AMBIGUOUS',
                                'ambiguous_correct': reference['status'] == 'AMBIGUOUS' and correct,
                                'unknown_expected': reference['status'] == 'UNKNOWN',
                                'unknown_correct': reference['status'] == 'UNKNOWN' and correct,
                                'unsupported_resolution': unsupported, 'probe_count': len(row['probe_trace']),
                                'wrong_probe_count': wrong, 'prepare_seconds': row['prepare_seconds'],
                                'bind_seconds': row['bind_seconds']}.items():
                g[name] += value
    by_case = defaultdict(dict)
    for row in runs:
        by_case[row['case_id']][row['method']] = row['result']
    disagreements = [cid for cid, methods in by_case.items()
                     if methods['constrained_graph']['status'] != methods['relational_sql']['status']
                     or canonical(methods['constrained_graph']['bindings']) != canonical(methods['relational_sql']['bindings'])]
    output = {'scope': 'development mechanical cases and historical compatibility; not independent incidents',
              'groups': dict(groups), 'graph_sql_disagreement_cases': disagreements, 'details': details}
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'summary': {k: v for k, v in groups.items() if k.startswith(('mechanical/', 'historical/'))},
                      'graph_sql_disagreements': len(disagreements)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
