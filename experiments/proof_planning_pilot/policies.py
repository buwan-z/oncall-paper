"""Public proof obligations, no hidden labels or unqueried observations."""
from __future__ import annotations

from adapter import base_engine
from common import PRIORITY, TOOLS
from evidence import evaluate, conclusion

ROUTES = {
    'identity': [('session', 'rule')],
    'activity': [('source',), ('source_summary',)],
    'connection': [('session',)],
    'contract': [('session', 'rule'), ('discovery', 'rule')],
    'content': [('session', 'rule', 'ws', 'source')],
    'continuity': [('client',), ('client', 'stream')],
    'control': [('registry',), ('registry', 'session', 'rule', 'ws', 'source')],
    'coverage': [('session', 'rule', 'ws', 'source'), ('session', 'rule', 'ws', 'source_summary')],
}


def static_policy(order):
    ranks = {tool: i for i, tool in enumerate(order)}
    def select(choices, task, observed):
        return min(range(len(choices)), key=lambda i: (ranks[choices[i][0]['tool']],
                   min(a['order'] for a in choices[i])))
    return select


def proof_policy(power=1, closing_bonus=0., weighted=False, conditional=True):
    def select(choices, task, observed):
        utilities = [0.] * len(choices)
        for observation in observed:
            target, ctx, facts = observation['target'], observation['ctx'], observation['facts']
            states = evaluate(facts, ctx, target, task['window'])
            if conclusion(states)['complete']:
                continue
            for goal, state in states.items():
                if state['state'] in ('clear', 'issue'):
                    continue
                routes = ROUTES[goal]
                if conditional:
                    if goal == 'continuity' and 'client' in facts:
                        routes = [('client', 'stream')]
                    if goal == 'control' and facts.get('registry', {}).get('data', {}).get('has_503'):
                        routes = [('registry', 'session', 'rule', 'ws', 'source')]
                if goal in ('content', 'control') and facts.get('rule', {}).get('data', {}).get('has_exclusions'):
                    routes = [tuple(route) + ('field_policy',) for route in routes]
                for i, actions in enumerate(choices):
                    action = actions[0]
                    tool = action['tool']
                    if action['ctx'][base_engine.SUBJECT[tool]] != ctx[base_engine.SUBJECT[tool]]:
                        continue
                    gains = []
                    for route in routes:
                        missing = [t for t in route if t not in facts]
                        if tool not in missing:
                            continue
                        remaining = sum(TOOLS[t] if weighted else 1 for t in missing)
                        gains.append((1. + closing_bonus * (len(missing) == 1)) / remaining**power)
                    utilities[i] += max(gains, default=0.)
        return min(range(len(choices)), key=lambda i: (
            -utilities[i] / (TOOLS[choices[i][0]['tool']] if weighted else 1),
            PRIORITY[choices[i][0]['tool']], min(a['order'] for a in choices[i])))
    return select


def conditional_rule(order):
    fixed = static_policy(order)
    def select(choices, task, observed):
        # A deliberately strengthened branch baseline: use observed reconnects
        # or a known control-plane error to finish a short evidence certificate.
        desired = set()
        for observation in observed:
            facts = observation['facts']
            client = facts.get('client', {}).get('data', {})
            if client.get('connections', 0) > 1 and 'timed out' in client.get('errors', []):
                desired.add('stream')
            if facts.get('registry', {}).get('data', {}).get('has_503'):
                desired.update(t for t in ('session', 'rule', 'ws', 'source') if t not in facts)
        matching = [i for i, actions in enumerate(choices) if actions[0]['tool'] in desired]
        if matching:
            return min(matching, key=lambda i: (PRIORITY[choices[i][0]['tool']], min(a['order'] for a in choices[i])))
        return fixed(choices, task, observed)
    return select
