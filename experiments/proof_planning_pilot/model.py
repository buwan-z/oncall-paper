"""Training-world simulator and observation-conditioned one-step rollout.

Worlds are built ONLY from development observations. At deployment the policy
receives an observed prefix, matches its abstract signature and averages future
cost over compatible training worlds. It never reads test responses in advance.
Final answers still come solely from the frozen evidence checker.
"""
from __future__ import annotations

from functools import lru_cache
from copy import deepcopy

from adapter import base_engine
from binding import graph_bind
from catalog import condition
from common import TOOLS, PRIORITY, KEYS, digest
from evidence import evaluate, conclusion
from policies import static_policy, conditional_rule

GLOBAL_TOOLS = {t for t, subject in base_engine.SUBJECT.items() if subject in ('session', 'consumer')}


def action_names(targets):
    return [(tool, '*') if tool in GLOBAL_TOOLS else (tool, target['id'])
            for tool in TOOLS for target in (targets[:1] if tool in GLOBAL_TOOLS else targets)]


def observation_signature(tool, record, target, facts):
    data = record.get('data', {})
    common = (record.get('execution'), record.get('coverage', {}).get('complete'),
              record.get('coverage', {}).get('attested'))
    if tool == 'session':
        value = (data.get('state'), data.get('effective_attested'), data.get('version_conflict', False))
    elif tool == 'rule':
        value = (data.get('actual_device') == target['device'], data.get('actual_topic') == target['topic'],
                 data.get('has_exclusions', False), data.get('prefix_peer', False))
    elif tool == 'source':
        value = (bool(data.get('events')), data.get('complete'))
    elif tool == 'source_summary':
        value = (data.get('count', 0) > 0, data.get('complete'), data.get('exact_window'))
    elif tool == 'ws':
        # Identities/counts/order and raw-vs-filtered encoding are not case labels.
        value = (data.get('available'), tuple(sorted(bool(x) for x in data.get('observations', {}).values())))
    elif tool == 'registry':
        value = (data.get('has_503'), data.get('cached'))
    elif tool == 'client':
        value = (data.get('connections', 0) > 1, 'timed out' in data.get('errors', []),
                 data.get('reconnect_on_idle'), data.get('timeout'))
    elif tool == 'stream':
        times = sorted(data.get('times', []))
        gap = max((b-a for a, b in zip(times, times[1:])), default=None)
        timeout = facts.get('client', {}).get('data', {}).get('timeout', 2.)
        value = (data.get('complete'), gap is not None, gap is not None and gap > timeout)
    elif tool == 'discovery':
        value = tuple(data.get(k) for k in ('effective_attested', 'replaced', 'device_mapping_missing',
                                          'session_mapping_missing', 'version_conflict'))
    else:
        value = tuple(sorted(data.get('allowed_fields', [])))
    return common + (value,)


def view_signature(task, observations):
    seen, goals, observations_by_id = {}, [], {o['target']['id']: o for o in observations}
    for target in task['targets']:
        observation = observations_by_id.get(target['id'])
        if observation is None:
            goals.append(('binding_gap',))
            continue
        ctx, facts = observation['ctx'], observation['facts']
        states = evaluate(facts, ctx, target, task['window'])
        goals.append(tuple((g, s['state'], s['label']) for g, s in states.items()))
        for tool, record in facts.items():
            key = (tool, '*' if tool in GLOBAL_TOOLS else target['id'])
            seen[key] = observation_signature(tool, record, target, facts)
    return digest([sorted(seen.items()), goals])


class World:
    def __init__(self, public, sops):
        self.task = public['task']
        self.sops = sops
        self.names = action_names(self.task['targets'])
        self.ids = {name: i for i, name in enumerate(self.names)}
        self.contexts, self.responses = {}, {}
        for target in self.task['targets']:
            rows = graph_bind(public['graph'], self.task, target)
            good = len(rows) == 1 and all(rows[0].get(k) for k in KEYS)
            self.contexts[target['id']] = rows[0] if good else None
            if not good:
                continue
            ctx = rows[0]
            for tool in TOOLS:
                key = (tool, '*' if tool in GLOBAL_TOOLS else target['id'])
                record = deepcopy(public['backend'][tool + '/' + ctx[base_engine.SUBJECT[tool]]])
                record['ref'] = 'model/' + str(self.ids[key])
                self.responses[self.ids[key]] = record
        self.states = {}
        self.follow_cache = {}

    def state(self, mask):
        if mask in self.states:
            return self.states[mask]
        observations, choices, conclusions, desired = [], {}, {}, set()
        for target in self.task['targets']:
            tid = target['id']
            ctx = self.contexts[tid]
            if ctx is None:
                conclusions[tid] = 'UNKNOWN'
                continue
            facts = {tool: self.responses[self.ids[(tool, '*' if tool in GLOBAL_TOOLS else tid)]]
                     for tool in TOOLS if mask & (1 << self.ids[(tool, '*' if tool in GLOBAL_TOOLS else tid)])}
            observations.append({'target': target, 'ctx': ctx, 'facts': facts})
            states = evaluate(facts, ctx, target, self.task['window'])
            answer = conclusion(states)
            conclusions[tid] = answer['status']
            client = facts.get('client', {}).get('data', {})
            if client.get('connections', 0) > 1 and 'timed out' in client.get('errors', []):
                desired.add('stream')
            if facts.get('registry', {}).get('data', {}).get('has_503'):
                desired.update(t for t in ('session', 'rule', 'ws', 'source') if t not in facts)
            if answer['complete']:
                continue
            for sop in self.sops:
                if states[sop['goal']]['state'] in ('clear', 'issue') and any(
                    b.get('when_goal_terminal') and b.get('action') == 'stop_this_investigation' for b in sop['branches']):
                    continue
                applicable = condition(sop, facts)
                if applicable is False:
                    continue
                for step_number, step in enumerate(sop['steps']):
                    tool = step['tool']
                    if tool in facts or tool not in self.task['available_tools']:
                        continue
                    if any(t not in facts for t in step['requires']):
                        continue
                    if sop['condition'] and applicable is None and tool != sop['condition']['path'].split('.')[0]:
                        continue
                    if step.get('when') and not base_engine.when_matches(step['when'], facts):
                        continue
                    if any(tool in b.get('skip_tools', []) and base_engine.when_matches(b['when'], facts)
                           for b in sop['branches'] if 'when' in b):
                        continue
                    ident = self.ids[(tool, '*' if tool in GLOBAL_TOOLS else tid)]
                    order = (sop['order'], step_number, tid)
                    choices[ident] = min(choices.get(ident, order), order)
        state = {'legal': tuple(sorted(choices)), 'order': choices, 'desired': desired,
                 'signature': view_signature(self.task, observations), 'conclusions': conclusions}
        self.states[mask] = state
        return state

    def follow(self, mask, order, branch=False):
        key = (mask, tuple(order), branch)
        if key in self.follow_cache:
            return self.follow_cache[key]
        state = self.state(mask)
        if not state['legal']:
            self.follow_cache[key] = 0
            return 0
        ranks = {tool: i for i, tool in enumerate(order)}
        matched = [i for i in state['legal'] if self.names[i][0] in state['desired']] if branch else []
        if matched:
            action = min(matched, key=lambda i: (PRIORITY[self.names[i][0]], state['order'][i]))
        else:
            action = min(state['legal'], key=lambda i: (ranks[self.names[i][0]], state['order'][i]))
        value = 1 + self.follow(mask | (1 << action), order, branch)
        self.follow_cache[key] = value
        return value


class Rollout:
    def __init__(self, training_worlds, order, branch=True, depth=1, max_nodes=100000):
        self.worlds, self.order, self.branch = training_worlds, tuple(order), branch
        self.depth, self.max_nodes = depth, max_nodes
        self.decisions = {}
        self.value_cache = {}
        self.cap_hits = 0
        self.fallbacks = self.calls = 0

    def base_value(self, mask, ids):
        return sum(self.worlds[i].follow(mask, self.order, self.branch) for i in ids)/len(ids)

    def after(self, mask, ids, action, depth):
        next_mask = mask | (1 << action)
        partitions = {}
        for i in ids:
            signature = self.worlds[i].state(next_mask)['signature']
            partitions.setdefault(signature, []).append(i)
        return 1 + sum(len(part)*self.value(next_mask, tuple(part), depth) for part in partitions.values())/len(ids)

    def value(self, mask, ids, depth):
        if depth == 0:
            return self.base_value(mask, ids)
        key = (mask, ids, depth)
        if key not in self.value_cache:
            if len(self.value_cache) >= self.max_nodes:
                self.cap_hits += 1
                return self.base_value(mask, ids)
            legal = set(self.worlds[ids[0]].state(mask)['legal'])
            for i in ids[1:]:
                legal.intersection_update(self.worlds[i].state(mask)['legal'])
            if legal:
                self.value_cache[key] = min(self.after(mask, ids, action, depth-1) for action in legal)
            else:
                self.value_cache[key] = self.base_value(mask, ids)
        return self.value_cache[key]

    def __call__(self, choices, task, observed):
        self.calls += 1
        n = len(task['targets'])
        names = action_names(task['targets'])
        ids = {name: i for i, name in enumerate(names)}
        mask = 0
        for o in observed:
            for tool in o['facts']:
                mask |= 1 << ids[(tool, '*' if tool in GLOBAL_TOOLS else o['target']['id'])]
        signature = view_signature(task, observed)
        def identity(actions):
            a = actions[0]
            return ids[(a['tool'], '*' if a['tool'] in GLOBAL_TOOLS else a['target'])]
        legal = {identity(actions): i for i, actions in enumerate(choices)}
        key = (n, mask, signature, tuple(sorted(legal)))
        if key not in self.decisions:
            compatible = tuple(i for i,w in enumerate(self.worlds) if len(w.task['targets']) == n and w.state(mask)['signature'] == signature)
            scores = []
            for action in legal:
                if compatible and all(action in self.worlds[i].state(mask)['legal'] for i in compatible):
                    cost = self.after(mask, compatible, action, self.depth-1)
                    scores.append((cost, self.order.index(names[action][0]), action))
            self.decisions[key] = min(scores)[2] if scores else None
        action = self.decisions[key]
        if action is None:
            self.fallbacks += 1
            # Unseen signatures trigger a conservative, frozen baseline ordering.
            fallback = conditional_rule(self.order) if self.branch else static_policy(self.order)
            return fallback(choices, task, observed)
        return legal[action]
