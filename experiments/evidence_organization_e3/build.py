"""Freeze paired development inputs and separate scoring references from old captures."""
from __future__ import annotations
import copy
import hashlib
import json
import random
from pathlib import Path

from materials import ARMS, prompt

ROOT = Path(__file__).resolve().parent
OLD = ROOT.parent / 'sop_graph_mvp'


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def main():
    old_tasks = {r['id']: r for r in json.loads((OLD / 'fixtures/tasks.json').read_text())}
    old_results = {r['task_id']: r['result'] for r in json.loads((OLD / 'results/deterministic.json').read_text())['results']
                   if r['result']['method'] == 'graph_sop'}
    definitions = [('T01', 'M06', 'timing', None), ('T02', 'M06', 'timing', 'client_gap_only'),
                   ('T03', 'M05', 'control', None), ('T04', 'M05', 'control', 'withheld_ws'),
                   ('T05', 'M01', 'fields', None), ('T06', 'M08', 'fields', None)]
    cases, gold, audit = {}, {}, []
    for task_id, original, family, mutation in definitions:
        wrapper = old_tasks[original]
        assert wrapper['llm_safe']
        task = copy.deepcopy(wrapper['public'])
        task.pop('available_tools', None)
        task.pop('tool_budget', None)
        records = []
        rng = random.Random(task_id + '/evidence-ids')
        ids = rng.sample(range(100, 999), len(old_results[original]['tool_trace']))
        for ident, trace in zip(ids, old_results[original]['tool_trace']):
            records.append({'evidence_id': f'E{ident}', 'tool': trace['tool'], 'scope': task['scope'],
                            'window': copy.deepcopy(trace['window']), 'bindings': copy.deepcopy(trace['bindings']),
                            'payload': copy.deepcopy(trace['payload'])})
        by_tool = {r['tool']: r for r in records}
        if mutation == 'client_gap_only':
            by_tool['client']['payload']['policy_and_events']['max_message_gap_seconds'] = 9.4
            for r in records:
                r['payload']['provenance'] = 'synthetic_counterfactual_of_controlled_history'
        if mutation == 'withheld_ws':
            old = by_tool['ws']['payload']
            by_tool['ws']['payload'] = {'scope': task['scope'], 'provenance': 'controlled_replay_with_unavailable_observation',
                                        'observations': [], 'sample_count': None, 'unavailable': True,
                                        'limitation': 'target WS observation was not acquired; this is not a zero-sample observation'}
        cases[task_id] = {'task': task, 'question_family': family, 'records': records}
        def ref(tool, pointer):
            return by_tool[tool]['evidence_id'] + '#' + pointer
        if family == 'timing':
            times = sorted(x['t'] for x in by_tool['source']['payload']['timing_samples'])
            gap = round(max(b-a for a, b in zip(times, times[1:])), 8)
            client = by_tool['client']['payload']['policy_and_events']
            facts = {
                'source_max_gap_seconds': {'value': gap, 'refs': [ref('source', '/timing_samples')]},
                'client_max_gap_seconds': {'value': client['max_message_gap_seconds'], 'refs': [ref('client', '/policy_and_events/max_message_gap_seconds')]},
                'timeout_seconds': {'value': client['receive_timeout_seconds'], 'refs': [ref('client', '/policy_and_events/receive_timeout_seconds')]}}
            status = 'IDLE_RECONNECT_PATTERN'
        elif family == 'control':
            facts = {
                'registry_503_observed': {'value': True, 'refs': [ref('registry', '/has_503'), ref('registry', '/requests')]},
                'target_sample_state': {'value': 'unobserved' if mutation else 'ok',
                                        'refs': [ref('ws', '/unavailable')] if mutation else [ref('ws', '/observations')]},
                'effective_contract_known': {'value': True, 'refs': [ref('rule', '/effective'), ref('session', '/session/static_contract_assumed')]}}
            status = 'UNKNOWN' if mutation else 'OBSERVED_PASS_WITH_CONTROL_ERROR'
        else:
            fields = set()
            for observation in by_tool['ws']['payload']['observations']:
                for item in observation['data']:
                    if item.get('device_name') == task['anchors']['device'] and item.get('device_topic') == task['anchors']['topic']:
                        fields.update(item.get('device_msg', {}))
            facts = {
                'declared_fields': {'value': by_tool['rule']['payload']['rule']['device_fields'], 'refs': [ref('rule', '/rule/device_fields')]},
                'observed_fields': {'value': sorted(fields), 'refs': [ref('ws', '/observations')]},
                'effective_contract_known': {'value': by_tool['rule']['payload']['effective'],
                                              'refs': [ref('rule', '/effective'), ref('session', '/session/static_contract_assumed')]}}
            status = 'UNKNOWN' if not facts['effective_contract_known']['value'] else 'CONTENT_VIOLATION'
        gold[task_id] = {'status': status, 'facts': facts, 'pair_group': {'timing': 'P1', 'control': 'P2', 'fields': 'P3'}[family]}
        audit.append({'task_id': task_id, 'original_task': original, 'source_kind': wrapper['source_kind'],
                      'mutation': mutation, 'pair_group': gold[task_id]['pair_group']})
    previews = []
    for task_id, case in cases.items():
        for arm in ARMS:
            previews.append({'task_id': task_id, 'arm': arm, 'messages': prompt(case, arm), 'preview_only': True})
    # Rotated condition order, two repeats, shuffled task order; no outcome-driven retry.
    schedule = []
    for repeat in range(2):
        task_ids = list(cases)
        random.Random(20261201 + repeat).shuffle(task_ids)
        for index, task_id in enumerate(task_ids):
            offset = (index + repeat * 2) % 4
            order = ARMS[offset:] + ARMS[:offset]
            for arm in order:
                schedule.append({'task_id': task_id, 'arm': arm, 'repeat': repeat + 1})
    dump(ROOT / 'fixtures/cases.json', cases)
    dump(ROOT / 'fixtures/gold.json', gold)
    dump(ROOT / 'fixtures/source_audit.json', {'tasks': audit, 'inputs': {
        str(p.relative_to(ROOT.parent)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [OLD/'fixtures/tasks.json', OLD/'results/deterministic.json']}})
    dump(ROOT / 'fixtures/schedule.json', schedule)
    dump(ROOT / 'results/prompt_preview.json', {'preview_only': True, 'destination': 'https://api.deepseek.com/v1/chat/completions',
                                               'model': 'deepseek-flash', 'planned_requests': len(schedule), 'max_tokens': 2400,
                                               'unique_prompts': previews})
    print(json.dumps({'cases': len(cases), 'unique_prompts': len(previews), 'planned_requests': len(schedule),
                      'actual_network_requests': 0}))


if __name__ == '__main__':
    main()
