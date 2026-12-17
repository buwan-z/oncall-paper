"""Audit evidence-coverage loss using frozen public input; never call a model."""
import json
from pathlib import Path

from materials import selected_records

ROOT = Path(__file__).resolve().parent


def main():
    case = json.loads((ROOT/'fixtures/cases.json').read_text())['T03']
    original = next(r for r in case['records'] if r['tool'] == 'source')
    retained = next(r for r in selected_records(case) if r['tool'] == 'source')
    times = sorted(original['payload']['send_times'])
    witnesses = sorted(x['send_started'] for x in original['payload']['source_ledger'])
    result = {
        'post_hoc_audit': True,
        'task': 'T03', 'source_evidence_id': original['evidence_id'],
        'full_in_window_send_count': len(times),
        'max_adjacent_send_gap_seconds': max(b-a for a,b in zip(times,times[1:])),
        'selected_content_witness_count': len(witnesses),
        'max_gap_between_content_witnesses_seconds': max(b-a for a,b in zip(witnesses,witnesses[1:])),
        'send_timeline_retained_in_C2_C3': 'send_times' in retained['payload'],
        'projection_notice_retained': retained['payload'].get('projection'),
        'conclusion': 'Gaps between projected content witnesses cannot establish source inactivity. Typed observation point alone does not preserve coverage.',
        'planned_followup_not_implemented': ['Retain coverage kind and original/shown counts.',
                                             'Preserve source activity summaries with lineage, or retain the complete timeline.',
                                             'Disallow absence claims from incomplete samples without a coverage guarantee.'],
    }
    (ROOT/'results/coverage_counterexample.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    main()
