"""Executable claim obligations. Inputs contain no case IDs or scoring labels."""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTRACTS = json.loads((ROOT/'contracts.json').read_text())


def matches(e, claim, fields):
    return e.get('scope') == claim['scope'] and all(e.get('subject', {}).get(k) == claim['subject'].get(k) for k in fields)


def covers(e, claim):
    coverage = e.get('coverage', {})
    return bool(coverage.get('attested') and coverage.get('mode') == 'complete'
                and e['window']['start'] <= claim['window']['start']
                and e['window']['end'] >= claim['window']['end'])


def overlaps(e, claim):
    return e['window']['start'] < claim['window']['end'] and e['window']['end'] > claim['window']['start']


def observations(e, claim):
    a, b = claim['window']['start'], claim['window']['end']
    if e['kind'] in ('source_timeline', 'ws_timeline'):
        values = sorted(float(t) for t in e['data']['times'] if a <= t < b)
        return len(values), max((y-x for x,y in zip(values, values[1:])), default=None)
    if e['kind'] in ('source_stats', 'ws_stats'):
        # Aggregated stats can only be reused at their exact declared window.
        if e['window'] != claim['window']:
            return None, None
        return e['data']['count'], e['data'].get('max_adjacent_gap')
    if e['kind'] == 'ws_message':
        return (1 if a <= e['data']['t'] < b else 0), None
    return None, None


def result(status, reason, evidence=(), need=None):
    return {'status': status, 'reason': reason, 'evidence_ids': sorted(e['id'] for e in evidence),
            'missing_requirement': need}


def contract_check(claim, evidence, relaxed=False):
    spec = CONTRACTS[claim['type']]
    relevant = [e for e in evidence if e['kind'] in spec['evidence_kinds']
                and e['observation_point'] == spec['observation_point']
                and matches(e, claim, spec['scope_fields']) and overlaps(e, claim)]
    operation = spec['operation']
    if not relevant:
        return result('UNKNOWN', 'no_matching_observation', need='matching object, observation point and window')
    if operation == 'extra_fields':
        samples = [e for e in relevant if (not spec.get('requires_same_message_id') or e['data'].get('message_id') == claim['message_id'])
                   and claim['window']['start'] <= e['data']['t'] < claim['window']['end']]
        if not samples:
            return result('UNKNOWN', 'target_message_unavailable', need='the requested message identity')
        configs = [e for e in evidence if e['kind'] == 'contract'
                   and e['observation_point'] == 'session_configuration'
                   and matches(e, claim, ('device','topic','session'))
                   and e['window']['start'] <= claim['window']['start']
                   and e['window']['end'] >= claim['window']['end']
                   and (relaxed or not spec.get('requires_effective_session_contract') or e['data'].get('effective') is True)]
        if not configs:
            return result('UNKNOWN', 'effective_contract_unavailable', samples, 'effective contract for this session/window')
        permitted = {tuple(sorted(e['data']['allowed_fields'])) for e in configs}
        if len(permitted) != 1 and spec.get('retain_conflicting_effective_contracts'):
            return result('UNKNOWN', 'conflicting_effective_contracts', configs, 'resolve effective-version conflict')
        allowed = set(sorted(permitted)[0])
        bad = [e for e in samples if set(e['data']['fields']) - allowed]
        if bad:
            return result('SUPPORTED', 'extra_field_witness', bad + configs)
        if relaxed or not spec.get('all_fields_needed_for_refutation') or all(e['data'].get('fields_complete') is True for e in samples):
            return result('REFUTED', 'requested_message_fields_within_contract', samples + configs)
        return result('UNKNOWN', 'partial_field_projection', samples, 'complete keys of the requested message')

    readings = [(e, *observations(e, claim)) for e in relevant]
    readings = [(e,n,g) for e,n,g in readings if n is not None]
    if not readings:
        return result('UNKNOWN', 'aggregate_window_mismatch', need='raw data or aggregate for the requested window')
    required = set(spec.get('complete_coverage_for', [])) if not relaxed else set()
    positive_status = 'REFUTED' if operation=='absence' else 'SUPPORTED'
    positive = [e for e,n,g in readings if n > 0 and (positive_status not in required or covers(e, claim))]
    zero_status = 'SUPPORTED' if operation=='absence' else 'REFUTED'
    complete = [(e,n,g) for e,n,g in readings if n == 0 and (zero_status not in required or covers(e, claim))]
    if operation in ('absence','presence'):
        if positive:
            return result('REFUTED' if operation=='absence' else 'SUPPORTED', 'positive_event_witness', positive)
        if complete:
            return result('SUPPORTED' if operation=='absence' else 'REFUTED', 'complete_zero_observation', [e for e,_,_ in complete])
        return result('UNKNOWN', 'coverage_not_complete', [e for e,_,_ in readings], 'attested complete observation of this window')
    # For an aggregate claim the required coverage is evaluated for its prospective verdict.
    complete = [(e,n,g) for e,n,g in readings if covers(e,claim) or
                (g is not None and ('SUPPORTED' if g > claim['threshold'] else 'REFUTED') not in required)]
    if not complete:
        return result('UNKNOWN', 'coverage_not_complete', [e for e,_,_ in readings], 'complete source timeline or traceable complete aggregate')
    usable = [(e,g) for e,n,g in complete if n >= spec['minimum_event_count'] and g is not None]
    if not usable:
        return result('UNKNOWN', 'fewer_than_two_events', [e for e,_,_ in complete], 'at least two events; maximum adjacent gap is undefined')
    verdicts = {g > claim['threshold'] for _,g in usable}
    if len(verdicts) != 1:
        return result('UNKNOWN', 'conflicting_complete_observations', [e for e,_ in usable], 'resolve complete-source disagreement')
    return result('SUPPORTED' if next(iter(verdicts)) else 'REFUTED', 'complete_adjacent_gap', [e for e,_ in usable])


def handwritten_check(c, records):
    """Independent procedural strong baseline. Does not call the declarative checker."""
    typ = c['type']
    source = typ.startswith('source_')
    pos = 'source_sender' if source else 'client_ws'
    kinds = {'source_timeline','source_stats'} if source else {'ws_message'} if typ=='unrequested_fields' else {'ws_timeline','ws_stats','ws_message'}
    fields = ('device','topic') if source else ('device','topic','session')
    selected = []
    for e in records:
        if (e['kind'] in kinds and e['observation_point']==pos and e['scope']==c['scope']
            and all(e['subject'].get(k)==c['subject'].get(k) for k in fields)
            and e['window']['start']<c['window']['end'] and e['window']['end']>c['window']['start']):
            selected.append(e)
    if not selected:
        return ('UNKNOWN','no_matching_observation')
    if typ=='unrequested_fields':
        samples=[e for e in selected if e['data'].get('message_id')==c['message_id']
                 and c['window']['start']<=e['data']['t']<c['window']['end']]
        if not samples:return ('UNKNOWN','target_message_unavailable')
        cfg=[]
        for e in records:
            if (e['kind']=='contract' and e['observation_point']=='session_configuration' and e['scope']==c['scope']
                and all(e['subject'].get(k)==c['subject'].get(k) for k in ('device','topic','session'))
                and e['window']['start']<=c['window']['start'] and e['window']['end']>=c['window']['end']
                and e['data'].get('effective') is True):cfg.append(e)
        if not cfg:return ('UNKNOWN','effective_contract_unavailable')
        choices={frozenset(e['data']['allowed_fields']) for e in cfg}
        if len(choices)>1:return ('UNKNOWN','conflicting_effective_contracts')
        allowed=next(iter(choices))
        if any(any(f not in allowed for f in e['data']['fields']) for e in samples):return ('SUPPORTED','extra_field_witness')
        if all(e['data'].get('fields_complete') is True for e in samples):return ('REFUTED','requested_message_fields_within_contract')
        return ('UNKNOWN','partial_field_projection')
    counts=[]
    for e in selected:
        if e['kind'].endswith('_timeline'):
            times=sorted(t for t in e['data']['times'] if c['window']['start']<=t<c['window']['end'])
            n=len(times);gap=max([b-a for a,b in zip(times,times[1:])],default=None)
        elif e['kind']=='ws_message':n=int(c['window']['start']<=e['data']['t']<c['window']['end']);gap=None
        else:
            if e['window']!=c['window']:continue
            n=e['data']['count'];gap=e['data'].get('max_adjacent_gap')
        full=(e['coverage']['mode']=='complete' and e['coverage'].get('attested') is True
              and e['window']['start']<=c['window']['start'] and e['window']['end']>=c['window']['end'])
        counts.append((n,gap,full))
    if not counts:return ('UNKNOWN','aggregate_window_mismatch')
    if typ in ('source_absent','target_received_any'):
        if any(n>0 for n,_,_ in counts):return ('REFUTED' if typ=='source_absent' else 'SUPPORTED','positive_event_witness')
        if any(full for _,_,full in counts):return ('SUPPORTED' if typ=='source_absent' else 'REFUTED','complete_zero_observation')
        return ('UNKNOWN','coverage_not_complete')
    full=[(n,g) for n,g,f in counts if f]
    if not full:return ('UNKNOWN','coverage_not_complete')
    gaps=[g for n,g in full if n>=2 and g is not None]
    if not gaps:return ('UNKNOWN','fewer_than_two_events')
    values={g>c['threshold'] for g in gaps}
    if len(values)>1:return ('UNKNOWN','conflicting_complete_observations')
    return ('SUPPORTED' if next(iter(values)) else 'REFUTED','complete_adjacent_gap')
