"""Deployment-first, deterministic synthetic interventions; never imports a planner.

Historical captures supply a documented interface/example, not new real incidents.
Reference labels are prescribed here before graph/observation projection.
"""
from __future__ import annotations

import argparse
import copy
import random
from pathlib import Path

from catalog import catalog, write_catalog
from common import ROOT, REPO, FAMILIES, KEYS, digest, dump, load, file_sha

WINDOW = {'start': 10.0, 'end': 20.0}
LABELS = {'target_mismatch': 'TARGET_MISMATCH', 'source_inactive': 'SOURCE_INACTIVE',
          'session_unavailable': 'SESSION_UNAVAILABLE', 'old_contract': 'OLD_CONTRACT_OBSERVED',
          'content_violation': 'CONTENT_VIOLATION', 'idle_reconnect': 'IDLE_RECONNECT_PATTERN',
          'control_error_with_reception': 'OBSERVED_PASS_WITH_CONTROL_ERROR',
          'insufficient_evidence': 'UNKNOWN'}
GLOBAL = {'session_unavailable', 'old_contract', 'idle_reconnect', 'control_error_with_reception'}


def make_case(family, candidates, targets, layout):
    rng = random.Random(f'e2-v1/{family}/{candidates}/{targets}/{layout}')
    uid = lambda: 'obj-' + f'{rng.getrandbits(96):024x}'
    scope = uid()
    public = {'task': {'scope': scope, 'symptoms': ['subscription_abnormal'],
                      'description': '应用的目标订阅数据接收异常，请给出观测支持的发现或证据缺口。',
                      'anchors': {'app': 'subscription-client', 'namespace': 'requested-tenant'},
                      'window': dict(WINDOW), 'version': 'observation-v1',
                      'targets': [{'id': f'target-{t}', 'device': f'sensor-{t}', 'topic': 'event_tick'} for t in range(targets)],
                      'available_tools': ['session', 'rule', 'source', 'source_summary', 'ws', 'client',
                                          'stream', 'registry', 'discovery', 'field_policy']},
              'graph': {'nodes': [], 'edges': []}, 'backend': {}}
    records = []
    chosen = rng.randrange(candidates)
    # Mode is paired across intervention/control, rather than encoding the label.
    mode = ('filtered', 'raw', 'filtered+raw')[(FAMILIES.index(family) + candidates + targets + layout//2) % 3]
    positive = layout % 2 == 0
    for c in range(candidates):
        shared = {key: uid() for key in ('application', 'session', 'consumer')}
        ns = 'requested-tenant' if c == chosen or c % 2 else 'other-tenant'
        opened, closed = (0., None) if c == chosen or not c % 2 else (0., 5.)
        # Every distractor is excluded by an explicit namespace OR lifecycle fact.
        if c != chosen and ns == 'requested-tenant':
            closed = 5.
        for t in range(targets):
            record = dict(shared, rule=uid(), channel=uid(), device=uid(), namespace=ns,
                          opened=opened, closed=closed, target_index=t, candidate=c,
                          device_name=f'sensor-{t}', topic='event_tick')
            records.append(record)

    nodes, edges, seen = public['graph']['nodes'], public['graph']['edges'], set()
    def node(ident, kind, name, attrs):
        if ident not in seen:
            seen.add(ident)
            nodes.append({'id': ident, 'kind': kind, 'name': name, 'scope': scope,
                          'fact_class': 'configuration', 'source': 'synthetic_deployment_projection', 'attrs': attrs})

    def edge(a, b, kind):
        item = {'scope': scope, 'start': a, 'end': b, 'type': kind}
        if item not in edges:
            edges.append(item)

    backend = public['backend']
    def observation(tool, subject, data, point, complete=True, execution='ok'):
        backend[f'{tool}/{subject}'] = {'execution': execution, 'scope': scope, 'subject': subject,
            'window': dict(WINDOW), 'version': 'observation-v1', 'observation_point': point,
            'coverage': {'complete': complete, 'attested': complete}, 'data': copy.deepcopy(data)}

    for r in records:
        t, real = r['target_index'], r['candidate'] == chosen
        fault = family if real and positive and (t == 0 or family in GLOBAL) else None
        node(r['application'], 'Application', 'subscription-client', {'namespace': r['namespace']})
        node(r['session'], 'ConsumerSession', 'connection', {'opened': r['opened'], 'closed': r['closed']})
        node(r['consumer'], 'Instance', 'consumer', {'namespace': r['namespace']})
        node(r['rule'], 'SubscriptionRule', 'rule', {'device_name': r['device_name'], 'topic': r['topic']})
        node(r['channel'], 'DataChannel', 'channel', {'device_name': r['device_name'], 'topic': r['topic']})
        node(r['device'], 'Device', r['device_name'], {'namespace': r['namespace']})
        for a, b, kind in [('application', 'rule', 'HAS_RULE'), ('rule', 'channel', 'SELECTS'),
                            ('channel', 'device', 'FOR_DEVICE'), ('application', 'session', 'HAS_SESSION'),
                            ('session', 'rule', 'CAPTURES_RULE'), ('session', 'consumer', 'HANDLED_BY')]:
            if fault == 'insufficient_evidence' and layout == 0 and kind == 'FOR_DEVICE':
                continue
            edge(r[a], r[b], kind)
        times = [10.5 + i * .5 for i in range(18)]
        if fault == 'source_inactive' or fault == 'insufficient_evidence' and layout == 2:
            times = []
        if fault == 'idle_reconnect':
            times = [10.5, 11., 15., 19.]
        complete = not (fault == 'insufficient_evidence' and layout == 2)
        events = [{'t': ts, 'parsed': {'sequence': i, 'white': i * 10, 'black': i * 100},
                   'raw': {'sequence': i, 'raw_value': r['device_name']}} for i, ts in enumerate(times)]
        observation('source', r['channel'], {'events': events, 'complete': complete}, 'source_sender', complete)
        summary = {'count': len(events), 'max_gap': max((b-a for a, b in zip(times, times[1:])), default=None),
                   'complete': complete, 'exact_window': True,
                   'lineage': {'source_digest': digest(events), 'operation': 'count/max adjacent gap in declared window'}}
        observation('source_summary', r['channel'], summary, 'source_sender', complete)
        observation('rule', r['rule'], {'declared_version': 'v2', 'allowed_fields': ['sequence', 'white'],
            'actual_device': 'different-sensor' if fault == 'target_mismatch' else r['device_name'],
            'actual_topic': r['topic'], 'topic_variant': 'standard', 'has_exclusions': False,
            'prefix_peer': False}, 'configuration_registry')
        observation('field_policy', r['rule'], {'allowed_fields': ['sequence', 'white']}, 'configuration_registry')

    for c in range(candidates):
        group = [r for r in records if r['candidate'] == c]
        r = group[0]
        fault = family if c == chosen and positive else None
        session_data = {'state': 'closed' if fault == 'session_unavailable' else 'open',
                        'namespace': r['namespace'], 'consumer': r['consumer'], 'mode': mode,
                        'effective_version': 'v1' if fault == 'old_contract' else 'v2',
                        'effective_attested': True, 'epoch': 'current'}
        observation('session', r['session'], session_data, 'session_runtime')
        observation('discovery', r['consumer'], {'effective_version': session_data['effective_version'],
            'effective_attested': True, 'replaced': False, 'device_mapping_missing': False,
            'session_mapping_missing': False, 'version_conflict': False}, 'runtime_discovery')
        observation('registry', r['consumer'], {'has_503': fault == 'control_error_with_reception',
            'statuses': [503] if fault == 'control_error_with_reception' else [200], 'cached': False}, 'control_plane')
        observation('client', r['session'], {'connections': 4 if fault == 'idle_reconnect' else 1,
            'errors': ['timed out'] if fault == 'idle_reconnect' else [], 'timeout': 2.,
            'reconnect_on_idle': fault == 'idle_reconnect', 'multi_source': len(group) > 1}, 'client')
        timelines = {x['channel']: backend['source/' + x['channel']]['data']['events'] for x in group}
        merged = sorted(e['t'] for events in timelines.values() for e in events)
        stream_complete = all(backend['source/' + x['channel']]['data']['complete'] for x in group)
        observation('stream', r['session'], {'times': merged, 'channels': sorted(timelines),
                    'complete': stream_complete}, 'source_sender', stream_complete)
        observed = {}
        for x in group:
            events = timelines[x['channel']]
            samples = []
            if events and fault != 'session_unavailable':
                e = events[-1]
                sample = {'t': e['t'] + .1, 'device': x['device_name'], 'topic': x['topic'], 'mode': mode}
                if mode != 'raw':
                    sample['device_msg'] = {k: e['parsed'][k] for k in ('sequence', 'white')}
                if mode != 'filtered':
                    sample['device_raw'] = dict(e['raw'])
                if fault == 'content_violation' and x['target_index'] == 0:
                    if mode != 'raw':
                        sample['device_msg'] = {k: e['parsed'][k] for k in ('sequence', 'black')}
                    else:
                        sample['device_raw']['raw_value'] = 'incompatible-content'
                samples.append(sample)
            observed[x['channel']] = samples
        observation('ws', r['session'], {'available': True, 'observations': observed,
            'partial_targets': any(not x for x in observed.values())}, 'client_ws')

    # Truth is deployment-first, not the return value of graph_bind or interpret.
    expected = {}
    for target in public['task']['targets']:
        t = int(target['id'].split('-')[1])
        r = next(x for x in records if x['candidate'] == chosen and x['target_index'] == t)
        abnormal = positive and (t == 0 or family in GLOBAL)
        expected[target['id']] = {'label': LABELS[family] if abnormal else 'OBSERVED_PASS',
            'binding_status': 'UNKNOWN' if abnormal and family == 'insufficient_evidence' and layout == 0 else 'RESOLVED',
            'bindings': [{k: r[k] for k in KEYS}],
            'basis': 'prescribed intervention plus independently specified observable support requirements'}
    rng.shuffle(nodes)
    rng.shuffle(edges)
    return public, {'targets': expected}, {'family': family, 'candidates': candidates, 'targets': targets,
        'layout': layout, 'split': 'development' if layout < 2 else 'evaluation',
        'intervention': positive, 'source_kind': 'synthetic_controlled_mechanism',
        'dependency_group': family, 'independent_real_incidents': 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--original-manifest', type=Path, default=Path('/tmp/sop_e2_original_manifest.json'))
    args = parser.parse_args()
    cases, gold, index = {}, {}, {}
    for family in FAMILIES:
        for n in (1, 4, 8):
            for t in (1, 2, 4):
                for layout in range(4):
                    ident = 'case-' + digest([family, n, t, layout])[:16]
                    cases[ident], gold[ident], index[ident] = make_case(family, n, t, layout)
    write_catalog()
    dump(ROOT/'fixtures/public_cases.json', cases)
    dump(ROOT/'fixtures/gold.json', gold)
    dump(ROOT/'fixtures/index.json', index)
    # Condition examples are hand-specified minimal public observations, not model outputs.
    examples = []
    for sop in catalog():
        for applicable in (True, False):
            if sop['condition']:
                tool, field = sop['condition']['path'].split('.')
                wanted = sop['condition']['equals']
                other = not wanted if isinstance(wanted, bool) else 'different-condition'
                facts = {tool: {'execution': 'ok', 'data': {field: wanted if applicable else other}}}
                symptoms = ['subscription_abnormal']
            else:
                facts, symptoms = {}, ['subscription_abnormal'] if applicable else ['unrelated_symptom']
            examples.append({'sop_id': sop['id'], 'applicable': applicable, 'symptoms': symptoms, 'facts': facts})
    dump(ROOT/'fixtures/sop_examples.json', examples)
    historical_paths = [REPO/'experiments/delivery_semantics_pilot/captures/run03/source_ledger.json',
                        REPO/'experiments/delivery_semantics_pilot/captures/run03/events.json',
                        REPO/'experiments/sop_graph_mvp/SCHEMA.md',
                        REPO/'experiments/claim_contract_pilot/contracts.json']
    ledger = load(historical_paths[0])
    dump(ROOT/'fixtures/source_audit.json', {
        'historical_interface_references': [{'path': str(p.relative_to(REPO)), 'sha256': file_sha(p)} for p in historical_paths],
        'historical_example': {k: ledger[0][k] for k in ('device_name', 'device_topic', 'parsed', 'raw')},
        'usage': 'Historical schema/example only. All 288 deployment/event worlds are synthetic; no new real capture.',
        'gold_independence': 'Labels prescribed before graph projection; builder imports no binding or planner implementation.'})
    if not (ROOT/'ORIGINAL_MANIFEST.json').exists():
        dump(ROOT/'ORIGINAL_MANIFEST.json', load(args.original_manifest))
    print({'cases': len(cases), 'sops': len(catalog()), 'condition_examples': len(examples), 'network_requests': 0})


if __name__ == '__main__':
    main()
