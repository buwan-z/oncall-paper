"""Bounded, instrumented offline investigation. Public inputs only."""
from __future__ import annotations

import copy
import time

from binding import SQLBinder, graph_bind
from catalog import condition
from common import KEYS, TOOLS, PRIORITY, digest, encoded
from evidence import GOALS, evaluate, conclusion

SUBJECT = {'session': 'session', 'rule': 'rule', 'ws': 'session', 'source': 'channel',
           'source_summary': 'channel', 'client': 'session', 'stream': 'session',
           'registry': 'consumer', 'discovery': 'consumer', 'field_policy': 'rule'}
POINT = {'session': 'session_runtime', 'rule': 'configuration_registry', 'ws': 'client_ws',
         'source': 'source_sender', 'source_summary': 'source_sender', 'client': 'client',
         'stream': 'source_sender', 'registry': 'control_plane', 'discovery': 'runtime_discovery',
         'field_policy': 'configuration_registry'}


def when_matches(guard, facts):
    tool, field = guard['path'].split('.', 1)
    return facts.get(tool, {}).get('execution') == 'ok' and facts[tool]['data'].get(field) == guard['equals']


class Replay:
    def __init__(self, backend, task):
        self.backend, self.task = backend, task
        self.records, self.trace = {}, []

    def identity(self, tool, ctx):
        return (tool, ctx[SUBJECT[tool]], self.task['scope'],
                self.task['window']['start'], self.task['window']['end'], self.task['version'])

    def call(self, tool, ctx, owners):
        ident = self.identity(tool, ctx)
        record = copy.deepcopy(self.backend.get(f'{tool}/{ident[1]}', {'execution': 'unavailable', 'data': {}}))
        valid = (record.get('scope') == self.task['scope'] and record.get('subject') == ident[1]
                 and record.get('window') == self.task['window'] and record.get('version') == self.task['version']
                 and record.get('observation_point') == POINT[tool])
        if not valid:
            record = {'execution': 'unavailable', 'scope': self.task['scope'], 'subject': ident[1],
                      'window': self.task['window'], 'version': self.task['version'],
                      'data': {}, 'coverage': {}, 'rejection': 'missing or incompatible scope/window/version'}
        record['ref'] = 'E-' + digest(ident)[:20]
        self.records[ident] = record
        self.trace.append({'request': {'tool': tool, 'subject': ident[1], 'scope': ident[2],
                           'window': self.task['window'], 'version': ident[-1]},
                           'owners': sorted(owners), 'relative_cost': TOOLS[tool],
                           'response_bytes': len(encoded(record)), 'observation': record})
        return record


def run(public, sops, method='adaptive', budget=64):
    started = time.perf_counter()
    sops = sorted(sops, key=lambda s: s['order'])
    task, graph = public['task'], public['graph']
    sharing = method != 'without_sharing'
    use_sop = method != 'without_sop'
    replay = Replay(public['backend'], task)
    active_sops = [s for s in sops if set(s['symptoms_any']) & set(task['symptoms'])]
    core = {s['goal']: s for s in sops[:8]}
    sql = SQLBinder(graph) if method == 'rule_sql' else None
    contexts, binding_status = {}, {}
    for target in task['targets']:
        rows = sql.bind(task, target) if sql else graph_bind(graph, task, target, method != 'without_binding_constraints')
        contexts[target['id']] = rows
        binding_status[target['id']] = ('UNKNOWN' if not rows or any(any(not r[k] for k in KEYS) for r in rows)
                                        else 'RESOLVED' if len(rows) == 1 else 'AMBIGUOUS')
    if sql:
        sql.close()
    prepared = time.perf_counter()
    local = {}
    trace_decisions = []
    first_sufficient = {}
    own = lambda target, sop: target['id'] + '/' + sop['id']

    def facts_for(ctx, owner):
        if not sharing:
            return local.get(owner, {})
        return {tool: replay.records[replay.identity(tool, ctx)] for tool in TOOLS
                if ctx.get(SUBJECT[tool]) and replay.identity(tool, ctx) in replay.records}

    def target_states(target):
        if binding_status[target['id']] != 'RESOLVED':
            return None
        ctx = contexts[target['id']][0]
        if sharing:
            return evaluate(facts_for(ctx, ''), ctx, target, task['window'])
        return {g: evaluate(facts_for(ctx, own(target, core[g])), ctx, target, task['window'])[g] for g in GOALS}

    for _ in range(budget):
        states = {t['id']: target_states(t) for t in task['targets']}
        answers = {t['id']: conclusion(states[t['id']]) for t in task['targets'] if states[t['id']] is not None}
        for tid, answer in answers.items():
            if answer['complete']:
                first_sufficient.setdefault(tid, len(replay.trace))
        if method != 'full_sop' and all(binding_status[t['id']] != 'RESOLVED' or answers[t['id']]['complete'] for t in task['targets']):
            break
        actions = []
        for target in task['targets']:
            tid = target['id']
            if binding_status[tid] != 'RESOLVED' or method != 'full_sop' and answers[tid]['complete']:
                continue
            ctx = contexts[tid][0]
            procedures = active_sops if use_sop else [{'id': 'generic', 'order': 0, 'goal': 'generic', 'condition': None,
                                                       'steps': [{'id': t, 'tool': t, 'requires': []} for t in TOOLS]}]
            for sop in procedures:
                owner = own(target, sop)
                facts = facts_for(ctx, owner)
                observed_states = evaluate(facts, ctx, target, task['window'])
                if (use_sop and observed_states[sop['goal']]['state'] in ('clear', 'issue') and any(
                        b.get('when_goal_terminal') and b.get('action') == 'stop_this_investigation' for b in sop.get('branches', []))):
                    continue
                applicable = condition(sop, facts)
                if applicable is False:
                    continue
                for index, step in enumerate(sop['steps']):
                    tool = step['tool']
                    if tool in facts or tool not in task['available_tools']:
                        continue
                    if not ctx.get(SUBJECT[tool]):
                        continue
                    if use_sop:
                        if any(t not in facts for t in step['requires']):
                            continue
                        if sop['condition'] and applicable is None and tool != sop['condition']['path'].split('.')[0]:
                            continue
                        if step.get('when') and not when_matches(step['when'], facts):
                            continue
                        if any(tool in b.get('skip_tools', []) and when_matches(b['when'], facts)
                               for b in sop.get('branches', []) if 'when' in b):
                            continue
                    action = {'tool': tool, 'ctx': ctx, 'target': tid, 'sop': sop['id'],
                              'step': sop['id'] + '/' + step['id'], 'owner': owner,
                              'order': (sop['order'], index, tid), 'goal': sop['goal']}
                    actions.append(action)
        if not actions:
            break
        # All main methods receive identical request deduplication, including full_sop.
        grouped = {}
        for action in actions:
            key = replay.identity(action['tool'], action['ctx'])
            if not sharing:
                key = (*key, action['owner'])
            grouped.setdefault(key, []).append(action)
        choices = list(grouped.values())
        if method == 'full_sop':
            selected = min(choices, key=lambda aa: min(a['order'] for a in aa))
        elif method in ('rule_graph', 'rule_sql'):
            selected = min(choices, key=lambda aa: (PRIORITY[aa[0]['tool']], min(a['order'] for a in aa)))
        elif method == 'without_sop':
            selected = min(choices, key=lambda aa: (TOOLS[aa[0]['tool']], aa[0]['tool'], min(a['order'] for a in aa)))
        else:
            def score(aa):
                # Visible goal coverage per cost, including cross-target sharing.
                benefit = len({(a['target'], a['goal']) for a in aa})
                return (-benefit / TOOLS[aa[0]['tool']], PRIORITY[aa[0]['tool']], min(a['order'] for a in aa))
            selected = min(choices, key=score)
        first = selected[0]
        record = replay.call(first['tool'], first['ctx'], [a['owner'] for a in selected])
        for a in selected:
            local.setdefault(a['owner'], {})[a['tool']] = record
        trace_decisions.append({'request_index': len(replay.trace), 'selected_steps': sorted({a['step'] for a in selected}),
                                'candidate_requests': len(choices)})

    results = {}
    for target in task['targets']:
        tid = target['id']
        if binding_status[tid] != 'RESOLVED':
            answer = {'status': 'UNKNOWN', 'complete': True, 'evidence_refs': [],
                      'gaps': ['binding ' + binding_status[tid].lower() + '; retain candidates without choosing the first']}
        else:
            answer = conclusion(target_states(target), exhausted=True)
            # Generic scheduling shares all returned evidence and uses the same public semantics.
            if answer['status'] != 'UNKNOWN':
                first_sufficient.setdefault(tid, len(replay.trace))
        results[tid] = dict(answer, binding_status=binding_status[tid], bindings=contexts[tid], localization='UNKNOWN',
                           first_sufficient_query=first_sufficient.get(tid))
    elapsed = time.perf_counter() - started
    stop = ('budget_exhausted' if len(replay.trace) == budget and any(x['status'] == 'UNKNOWN' for x in results.values())
            else 'supported_conclusion' if all(x['status'] != 'UNKNOWN' for x in results.values())
            else 'evidence_or_binding_gap')
    return {'targets': results, 'stop_reason': stop, 'queries': len(replay.trace),
            'relative_cost': sum(t['relative_cost'] for t in replay.trace),
            'response_bytes': sum(t['response_bytes'] for t in replay.trace),
            'request_reuse_count': sum(max(0, len(t['owners'])-1) for t in replay.trace),
            'repeated_queries': len(replay.trace)-len({digest(t['request']) for t in replay.trace}),
            'binding_prepare_seconds': prepared-started, 'offline_execution_seconds': elapsed,
            'trace': replay.trace, 'decisions': trace_decisions}
