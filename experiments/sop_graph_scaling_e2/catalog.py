"""Human-authored investigation procedures. Conditions inspect public observations."""
from __future__ import annotations

from common import ROOT, dump

GOAL_TOOLS = {
    'identity': [('session', 'rule')],
    'activity': [('source_summary',), ('source',)],
    'connection': [('session',)],
    'contract': [('session', 'rule'), ('discovery', 'rule')],
    'content': [('session', 'rule', 'ws', 'source')],
    'continuity': [('client', 'stream')],
    'control': [('registry', 'session', 'rule', 'ws', 'source')],
    'coverage': [('session', 'rule', 'source_summary', 'ws')],
}

# For catalog growth these specialized procedures add no new output labels or
# privileged facts. Each has an independent applicability condition and example.
DEFINITIONS = [
    ('binding', '业务对象与订阅目标核对', 'identity', None, None),
    ('source_activity', '源端窗口内活动核对', 'activity', None, None),
    ('session_connection', '会话连接状态核对', 'connection', None, None),
    ('effective_contract', '声明与实际生效版本核对', 'contract', None, None),
    ('content', '实际内容与契约核对', 'content', None, None),
    ('client_timeout', '客户端空闲超时与重连', 'continuity', None, None),
    ('control_delivery', '控制面错误与目标接收分别核对', 'control', None, None),
    ('coverage', '证据覆盖与缺口收敛', 'coverage', None, None),
    ('topic_mismatch', 'Topic 不一致专项', 'identity', 'rule.topic_variant', 'other'),
    ('old_session', '旧会话调查窗口专项', 'connection', 'session.epoch', 'old'),
    ('consumer_replaced', 'Consumer 实例变化专项', 'identity', 'discovery.replaced', True),
    ('raw_mode', 'raw 模式内容核对', 'content', 'session.mode', 'raw'),
    ('combined_mode', 'filtered+raw 模式内容核对', 'content', 'session.mode', 'filtered+raw'),
    ('registry_cache', '注册缓存与声明差异专项', 'contract', 'registry.cached', True),
    ('merged_activity', '共享会话多源时间轴核对', 'continuity', 'client.multi_source', True),
    ('partial_target', '共享会话局部目标缺样本', 'coverage', 'ws.partial_targets', True),
    ('field_exclusions', '字段包含与排除策略专项', 'content', 'rule.has_exclusions', True),
    ('prefix_rules', '前缀订阅规则干扰专项', 'identity', 'rule.prefix_peer', True),
    ('missing_device_mapping', '设备映射缺失核查', 'coverage', 'discovery.device_mapping_missing', True),
    ('missing_session_mapping', '会话映射缺失核查', 'coverage', 'discovery.session_mapping_missing', True),
    ('version_conflict', '配置版本冲突核查', 'contract', 'discovery.version_conflict', True),
    ('sampled_source', '源台账采样覆盖核查', 'activity', 'source_summary.complete', False),
    ('ws_unavailable', 'WebSocket 观测未取得核查', 'coverage', 'ws.available', False),
    ('aggregate_window', '统计窗口不匹配核查', 'activity', 'source_summary.exact_window', False),
]


def catalog():
    rows = []
    for number, (ident, title, goal, path, value) in enumerate(DEFINITIONS):
        tools = list(dict.fromkeys(t for route in GOAL_TOOLS[goal] for t in route))
        if path:
            guard_tool = path.split('.')[0]
            tools = [guard_tool] + [t for t in tools if t != guard_tool]
        else:
            guard_tool = None
        steps = []
        for tool in tools:
            prerequisites = []
            if guard_tool and tool != guard_tool:
                prerequisites.append(guard_tool)
            if tool == 'ws' and tool != guard_tool:
                prerequisites.append('session')
                if 'session' not in tools:
                    tools.append('session')
            steps.append({'id': tool, 'tool': tool, 'requires': sorted(set(prerequisites))})
        if goal in ('content', 'control'):
            steps.append({'id': 'policy', 'tool': 'field_policy', 'requires': ['rule'],
                          'when': {'path': 'rule.has_exclusions', 'equals': True}})
        branches = [{'when_goal_terminal': True, 'action': 'stop_this_investigation'}]
        if goal == 'continuity':
            branches.append({'when': {'path': 'client.connections', 'equals': 1}, 'skip_tools': ['stream']})
        rows.append({'id': ident, 'title': title, 'order': number,
                     'symptoms_any': ['subscription_abnormal'], 'goal': goal,
                     'condition': {'path': path, 'equals': value} if path else None,
                     'evidence_routes': [list(r) for r in GOAL_TOOLS[goal]], 'steps': steps,
                     'source': 'human-authored controlled mechanism procedure v1',
                     'branches': branches})
    return rows


def condition(sop, facts):
    guard = sop['condition']
    if guard is None:
        return True
    tool, field = guard['path'].split('.', 1)
    if tool not in facts or facts[tool].get('execution') != 'ok':
        return None
    return facts[tool].get('data', {}).get(field) == guard['equals']


def write_catalog():
    for sop in catalog():
        dump(ROOT / 'sops' / (sop['id'] + '.json'), sop)
