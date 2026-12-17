"""Evidence transforms use public tasks and observations, never scoring gold."""
from __future__ import annotations
import copy
import json

ARMS = ('C0_raw', 'C1_generic_compact', 'C2_business_selected', 'C3_typed_cards')
STATUSES = ['CONTENT_VIOLATION', 'OBSERVED_PASS', 'OBSERVED_PASS_WITH_CONTROL_ERROR',
            'UNKNOWN', 'LOCAL_ERROR', 'IDLE_RECONNECT_PATTERN', 'NO_RECONNECT_OBSERVED']
COMMON = '''你是设备订阅诊断的证据判读助手。材料来自隔离实验或历史回放，不是当前线上状态。
各记录的evidence_id和原始JSON Pointer组成证据引用，例如E012#/policy_and_events/max_message_gap_seconds。
所有展示形式遵守相同业务规则：源端活动时间与客户端接收时间属于不同观测位置；共享会话的源端空档要将全部订阅源的时间合并排序后计算相邻差，不能用单设备周期或客户端接收空档替代。max_message_gap_seconds位于client.policy_and_events时仅指客户端接收空档。receive_timeout_seconds为历史文档参数，不是summary实测字段。
订阅声明字段不能自动证明会话实际生效；rule.effective和session.static_contract_assumed明确受控静态契约是否可用于此回放，false时不能把表面字段差异断言成已确认交付违例。声明和输入存在不证明实际接收。WS unavailable表示未取得观测，不等于已经观测到0个样本。
注册HTTP503与目标收到相容数据可以共存。有限窗口missing/没有新样本不直接证明故障。PUBSUB不保证逐条送达；不要求最新序号。未取得中间阶段证据时localization填UNKNOWN。
仅输出一个JSON对象，不加markdown或额外reasoning文本。按requested_facts列出的全部槽填写facts，每项为slot/value/evidence_refs。证据不足value用null，不能杜撰；诊断status仍按证据决定。reason简短并区分观测来源。引用值必须出现在本次材料中；数组计算可引用整个数组。'''

REQUESTS = {
    'timing': [
        {'slot': 'source_max_gap_seconds', 'type': 'number_or_null', 'meaning': '整个目标会话所有订阅源合并时间轴的最大相邻空档，秒'},
        {'slot': 'client_max_gap_seconds', 'type': 'number_or_null', 'meaning': '客户端接收汇总最大空档，秒'},
        {'slot': 'timeout_seconds', 'type': 'number_or_null', 'meaning': '历史文档提供的客户端接收超时，秒'}],
    'control': [
        {'slot': 'registry_503_observed', 'type': 'boolean_or_null', 'meaning': '是否观测到注册接口503'},
        {'slot': 'target_sample_state', 'type': 'ok|missing|unobserved', 'meaning': '目标设备/Topic样本状态；未取得观测用unobserved'},
        {'slot': 'effective_contract_known', 'type': 'boolean_or_null', 'meaning': '是否具有可用于本次回放判断的已知静态会话契约'}],
    'fields': [
        {'slot': 'declared_fields', 'type': 'array_of_strings_or_null', 'meaning': '订阅声明字段，顺序不重要'},
        {'slot': 'observed_fields', 'type': 'array_of_strings_or_null', 'meaning': '目标WS filtered样本device_msg中实际出现的字段并集'},
        {'slot': 'effective_contract_known', 'type': 'boolean_or_null', 'meaning': '是否具有可用于本次回放判断的已知静态会话契约'}],
}


def selected_records(case):
    """Whitelists retain observations and limitations, not precomputed diagnosis."""
    family = case['question_family']
    allowed = {'timing': {'session', 'source', 'client'},
               'control': {'session', 'rule', 'registry', 'ws', 'source'},
               'fields': {'session', 'rule', 'ws', 'source'}}[family]
    selected = []
    for original in case['records']:
        if original['tool'] not in allowed:
            continue
        record = copy.deepcopy(original)
        record.pop('bindings', None)  # Target is supplied in the common task.
        payload = record['payload']
        payload.pop('scope', None)  # The immutable record scope remains present.
        if original['tool'] == 'ws':
            device, topic = case['task']['anchors']['device'], case['task']['anchors']['topic']
            # Replace irrelevant entries with explicit markers to preserve original JSON indexes.
            for observation in payload.get('observations', []):
                observation['data'] = [item if (item.get('device_name'), item.get('device_topic')) == (device, topic)
                                       else {'omitted': 'different target'} for item in observation.get('data', [])]
            payload['selection_notice'] = 'Only different-device/topic entries may be replaced by explicit omitted markers; original indexes are retained.'
        if original['tool'] == 'source' and family != 'timing':
            # This task needs source content witnesses, not a full input-frequency time series.
            payload.pop('send_times', None)
        selected.append(record)
    return selected


def pointer_escape(value):
    return str(value).replace('~', '~0').replace('/', '~1')


def typed_cards(records):
    positions = {'session': 'session_configuration', 'rule': 'configuration_registry',
                 'source': 'source', 'client': 'client', 'registry': 'control_plane', 'ws': 'client_ws'}
    cards = []
    for record in records:
        common = {'scope': record['scope'], 'window': record['window'],
                  'provenance': record['payload'].get('provenance'),
                  'observation_point': positions[record['tool']], 'tool': record['tool']}
        for field, value in record['payload'].items():
            if field in {'provenance', 'scope'}:
                continue
            # Nested objects remain verbatim. No numeric answers or diagnoses are computed here.
            cards.append(dict(common, evidence_ref=record['evidence_id'] + '#/' + pointer_escape(field),
                              kind=record['tool'] + '.' + field, value=copy.deepcopy(value)))
    return cards


def prompt(case, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    content = {'task': case['task'], 'requested_facts': REQUESTS[case['question_family']],
               'output_schema': {'status': STATUSES, 'facts': [{'slot': 'requested slot', 'value': 'typed value or null',
                                                            'evidence_refs': ['E012#/path/to/original/payload']}],
                                 'reason': '简短说明依据和限制', 'localization': 'UNKNOWN'}}
    if arm in ('C0_raw', 'C1_generic_compact'):
        content['evidence_records'] = copy.deepcopy(case['records'])
    elif arm == 'C2_business_selected':
        content['evidence_records'] = selected_records(case)
    else:
        content['evidence_cards'] = typed_cards(selected_records(case))
    serialized = json.dumps(content, ensure_ascii=False, indent=2) if arm == 'C0_raw' else json.dumps(content, ensure_ascii=False, separators=(',', ':'))
    return [{'role': 'system', 'content': COMMON}, {'role': 'user', 'content': serialized}]


def resolve_pointer(value, pointer):
    if pointer in ('', '/'):
        return value
    for token in pointer.lstrip('/').split('/'):
        token = token.replace('~1', '/').replace('~0', '~')
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def lookup_in_prompt(messages, reference):
    """Resolve a reference only if it is actually visible in this arm's message."""
    ident, pointer = reference.split('#', 1)
    material = json.loads(messages[1]['content'])
    for record in material.get('evidence_records', []):
        if record['evidence_id'] == ident:
            return resolve_pointer(record['payload'], pointer)
    for card in material.get('evidence_cards', []):
        prefix = card['evidence_ref']
        if reference == prefix:
            return card['value']
        if reference.startswith(prefix + '/'):
            return resolve_pointer(card['value'], reference[len(prefix):])
    raise KeyError(reference)
