"""Create deployment-first mechanical cases and traceable historical compatibility cases."""
from __future__ import annotations
import copy
import hashlib
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OLD = ROOT.parent / 'sop_graph_mvp'
KEYS = ('application', 'rule', 'channel', 'device', 'session', 'consumer')
FAMILIES = ('unique_name', 'namespace', 'session_window', 'consumer_uid', 'device_id',
            'missing_device_edge', 'missing_consumer_edge', 'ambiguous_session',
            'cross_scope', 'partial_lifecycle', 'identity_conflict')


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def key_binding(row, window):
    out = {k: row[k] for k in KEYS}
    out['window'] = {'start': max(window['start'], row['opened']),
                     'end': min(window['end'], row['closed'] if row['closed'] is not None else window['end'])}
    return out


def generated(family, count, seed):
    rng = random.Random(f'{family}/{count}/{seed}')
    def uid():
        return 'id-' + f'{rng.getrandbits(96):024x}'
    scope, app_id, app_name, device_name = uid(), uid(), 'app-' + uid()[3:9], 'dev-' + uid()[3:9]
    topic = 'event_tick'
    rows = []
    target = rng.randrange(count)
    for i in range(count):
        row = {k: uid() for k in KEYS}
        row.update(application=app_id, scope=scope, app_name=app_name, app_ns='global-app',
                   device_name=device_name, device_ns='ns-' + uid()[3:9], topic=topic,
                   session_name='session-' + uid()[3:9], consumer_name='consumer', opened=0., closed=None)
        if family in {'unique_name', 'partial_lifecycle', 'missing_device_edge', 'missing_consumer_edge', 'identity_conflict'} and i != target:
            row['device_name'] = 'dev-' + uid()[3:9]
        if family == 'session_window':
            row.update(opened=18. if i == target else 0., closed=30. if i == target else 10.)
        if family == 'cross_scope' and i != target:
            row.update(scope=uid(), application=uid())
        if family == 'partial_lifecycle' and i == target:
            row.update(opened=21., closed=24.)
        rows.append(row)
    wanted = rows[target]
    task = {'scope': scope, 'anchors': {'app': app_name, 'device': device_name, 'topic': topic},
            'window': {'start': 20., 'end': 25.}}
    if family == 'namespace':
        task['anchors']['device_namespace'] = wanted['device_ns']
    if family == 'device_id':
        task['anchors']['device'] = wanted['device']
    if family == 'consumer_uid':
        task['anchors']['consumer_instance'] = wanted['consumer']
    if family in {'missing_device_edge', 'missing_consumer_edge', 'identity_conflict'}:
        task['anchors']['session'] = wanted['session']
    gold_rows = rows if family == 'ambiguous_session' else [wanted]
    physical = [key_binding(row, task['window']) for row in gold_rows]
    expected_status = 'AMBIGUOUS' if len(gold_rows) > 1 else 'RESOLVED'
    expected = copy.deepcopy(physical)
    if family in {'missing_device_edge', 'missing_consumer_edge', 'identity_conflict'}:
        expected_status, expected = 'UNKNOWN', []

    # Only after the independent deployment intent/reference is set do we project graph facts.
    nodes, edges = {}, []
    def node(ident, kind, name, row, attrs):
        nodes[ident] = {'id': ident, 'kind': kind, 'name': name, 'scope': row['scope'],
                        'fact_class': 'inferred', 'source': 'mechanical_fixture', 'attrs': attrs}
    def edge(row, start, end, kind):
        edges.append({'scope': row['scope'], 'start': start, 'end': end, 'type': kind,
                      'fact_class': 'inferred', 'source': 'mechanical_fixture'})
    for row in rows:
        node(row['application'], 'Application', row['app_name'], row, {'namespace': row['app_ns']})
        node(row['rule'], 'SubscriptionRule', uid(), row,
             {'app_id': row['app_name'], 'device_name': row['device_name'], 'device_topic': topic})
        node(row['channel'], 'DataChannel', uid(), row, {'device_name': row['device_name'], 'device_topic': topic})
        node(row['device'], 'Device', row['device_name'], row, {'namespace': row['device_ns']})
        node(row['session'], 'ConsumerSession', row['session_name'], row,
             {'opened_elapsed': row['opened'], 'closed_elapsed': row['closed'], 'app_id': row['app_name']})
        node(row['consumer'], 'Instance', row['consumer_name'], row, {'role': 'consumer'})
        for a, b, kind in [('application', 'rule', 'HAS_RULE'), ('rule', 'channel', 'SELECTS'),
                           ('channel', 'device', 'FOR_DEVICE'), ('application', 'session', 'HAS_SESSION'),
                           ('session', 'rule', 'CAPTURES_RULE'), ('session', 'consumer', 'HANDLED_BY')]:
            if row is wanted and ((family == 'missing_device_edge' and kind == 'FOR_DEVICE')
                                   or (family == 'missing_consumer_edge' and kind == 'HANDLED_BY')):
                continue
            edge(row, row[a], row[b], kind)
        if family == 'cross_scope' and row is not wanted:
            # Deliberately corrupted cross-scope relation; node scopes still disagree.
            edges.append({'scope': scope, 'start': app_id, 'end': row['rule'], 'type': 'HAS_RULE',
                          'fact_class': 'inferred', 'source': 'mechanical_fixture'})
    if family == 'identity_conflict':
        nodes[wanted['device']]['name'] = 'another-' + uid()[3:9]
        nodes[wanted['channel']]['attrs']['device_name'] = nodes[wanted['device']]['name']
    ordered_nodes = list(nodes.values())
    rng.shuffle(ordered_nodes)
    rng.shuffle(edges)
    public = {'task': task, 'graph': {'nodes': ordered_nodes, 'edges': edges}}
    gold = {'status': expected_status, 'bindings': expected, 'physical_targets': physical,
            'deployment_records': rows,
            'basis': 'deployment specification before graph projection, plus declared observability intervention'}
    return public, gold


def historical():
    graph = json.loads((OLD / 'graph/business_graph.json').read_text())
    wrappers = json.loads((OLD / 'fixtures/tasks.json').read_text())
    manifest = json.loads((OLD / 'fixtures/source_manifest.json').read_text())
    by_scope = {o['scope']: o for o in manifest['origins']}
    output = []
    for wrapper in wrappers:
        task = copy.deepcopy(wrapper['public'])
        scope, a = task['scope'], task['anchors']
        subgraph = {'nodes': [n for n in graph['nodes'] if n['scope'] == scope],
                    'edges': [e for e in graph['edges'] if e['scope'] == scope]}
        origin = by_scope[scope]
        status, targets, basis = 'UNKNOWN', [], 'No captured Consumer instance mapping for full endpoint binding'
        source = origin
        if origin['kind'] == 'synthetic_config_uncertainty':
            source = by_scope[origin['derived_from_scope']]
        if source['kind'] == 'historical_real_docker_capture':
            capture = Path(source['source_path'])
            events = json.loads((capture / 'events.json').read_text())
            opened = next(e for e in events if e['kind'] == 'opened' and e['session'] == a['session'])
            closed = next((e['elapsed'] for e in events if e['kind'] == 'read_end' and e['session'] == a['session']), None)
            # Frozen schema IDs are documented by build_data.py, not returned by any binder.
            targets = [{
                'application': f'{scope}/Application/{a["app"]}',
                'rule': f'{scope}/SubscriptionRule/{a["app"]}/{a["device"]}/{a["topic"]}',
                'channel': f'{scope}/DataChannel/{a["device"]}/{a["topic"]}',
                'device': f'{scope}/Device/{a["device"]}',
                'session': f'{scope}/ConsumerSession/{a["session"]}',
                'consumer': f'{scope}/Instance/consumer',
                'window': {'start': max(task['window']['start'], opened['elapsed']),
                           'end': min(task['window']['end'], closed if closed is not None else task['window']['end'])}}]
            status = 'RESOLVED'
            basis = 'capture opened/read_end events plus dedicated Consumer harness endpoint; frozen ID mapping'
        output.append((wrapper['id'], {'graph': subgraph, 'task': task},
                       {'status': status, 'bindings': targets, 'physical_targets': targets, 'basis': basis},
                       wrapper['source_kind']))
    return output


def main():
    index, public, gold, probes = [], {}, {}, {}
    for family in FAMILIES:
        for count in (1, 4, 8):
            for seed in range(10):
                case = 'case-' + hashlib.sha256(f'{family}/{count}/{seed}'.encode()).hexdigest()[:14]
                public[case], gold[case] = generated(family, count, seed)
                probes[case] = [{k: row[k] for k in KEYS} for row in gold[case]['deployment_records']]
                index.append({'case_id': case, 'family': family, 'layout_count': count, 'seed': seed,
                              'source_kind': 'mechanical_generated', 'split': 'development_mechanism_check'})
    for original, data, reference, source_kind in historical():
        case = 'historical-' + original
        public[case], gold[case] = data, reference
        probes[case] = [{k: row[k] for k in KEYS} for row in reference['physical_targets']]
        index.append({'case_id': case, 'family': 'historical_binding', 'original_task_id': original,
                      'layout_count': None, 'seed': None, 'source_kind': source_kind,
                      'split': 'historical_compatibility_replay'})
    dump(ROOT / 'fixtures/public_cases.json', public)
    dump(ROOT / 'fixtures/gold.json', gold)
    dump(ROOT / 'fixtures/index.json', index)
    dump(ROOT / 'fixtures/probe_backend.json', probes)
    dump(ROOT / 'fixtures/provenance.json', {
        'mechanical_cases': 330, 'historical_cases': 9,
        'historical_inputs': {str(p.relative_to(ROOT.parent)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in [OLD / 'graph/business_graph.json', OLD / 'fixtures/tasks.json',
                                        OLD / 'fixtures/source_manifest.json', OLD / 'engine.py']},
        'note': 'Synthetic layout interventions and old capture compatibility only; no new live experiment.'})
    print(json.dumps({'generated': 330, 'historical': 9, 'families': len(FAMILIES)}))


if __name__ == '__main__':
    main()
