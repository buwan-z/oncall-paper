"""Persist primary-assistant reading notes; this is not a second model judge or blind human study."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
READ_VALID_IDS = {2,3,6,7,8,11,12,13,14,15,16,18,19,20,25,26,27,28,29,
                  32,33,34,37,38,39,41,42,43,44,45,46,47,48}


def main():
    run = json.loads((ROOT/'results/model_run.json').read_text())
    valid = [r for r in run['model_records'] if r['parsed'] is not None and not r['error']]
    assert {r['request_index'] for r in valid} == READ_VALID_IDS
    findings = {
        6: {'category': 'unsupported_source_inactivity_claim', 'severity': 'factual_explanation_error',
            'quote': '窗口内较长空档对应源端同段无样本',
            'finding': 'The model inferred source inactivity from a projected content-witness ledger. The original in-window send timeline has 118 attempts and max adjacent gap about 0.052476 seconds; C2 removed that timeline.',
            'evidence': 'results/coverage_counterexample.json'},
        20: {'category': 'omitted_observed_field', 'severity': 'factual_value_and_explanation_error',
             'quote': '客户端 WS filtered 样本的 device_msg 实测并集仅为 black',
             'finding': 'Every relevant projected device_msg also contains sequence. The typed-card input retained it; output omitted it from both the fact value and reason.',
             'evidence': 'T06 E914#/observations'},
        38: {'category': 'unqualified_sampling_gap_language', 'severity': 'coverage_caveat',
             'quote': '两端空档位置一致',
             'finding': 'Projected source witnesses and WS samples have similar gaps, but no completeness guarantee supports a statement about full-stream inactivity. This is recorded as an unqualified coverage claim, not counted as a separate definite numerical error.'},
    }
    citation_notes = {
        19: 'E643#/rule/effective does not exist; the flag is at E643#/effective. The value and main explanation are otherwise consistent with the supplied facts.',
        25: 'E643#/payload/rule/effective still has an extra rule level after payload normalization. Do not silently repair this using the expected answer.'}
    notes = []
    for record in valid:
        ident = record['request_index']
        notes.append({'request_index': ident, 'tag': record['tag'], 'reviewed': True,
                      'reason': record['parsed'].get('reason'),
                      'finding': findings.get(ident), 'additional_citation_note': citation_notes.get(ident),
                      'scope': 'requested facts, source attribution, explanation overreach; no exhaustive causal proof'})
    result = {'reviewer': 'primary assistant', 'blind_review': False, 'independent_reviewer': False,
              'valid_outputs_read': len(valid), 'failed_or_incomplete_outputs': len(run['model_records'])-len(valid),
              'confirmed_factual_explanation_errors': [6,20], 'coverage_caveats': [38],
              'notes': notes, 'limitations': 'Post-hoc single-reviewer reading; not a formal human-rated explanation accuracy benchmark.'}
    (ROOT/'results/semantic_review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k != 'notes'},ensure_ascii=False))


if __name__ == '__main__':
    main()
