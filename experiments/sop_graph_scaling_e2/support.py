"""Scoring-only proof checker, independent of runtime goal interpretation.

This validates observed patterns, not exclusive physical/code root causes.
"""
from __future__ import annotations


def supported(answer, trace, target, task):
    refs = answer.get('evidence_refs', [])
    unknown = answer['status'] == 'UNKNOWN'
    if unknown and answer.get('binding_status') in ('UNKNOWN', 'AMBIGUOUS'):
        return bool(answer.get('gaps'))  # Candidate correctness is checked separately.
    lookup = {r['observation']['ref']: r for r in trace}
    if not refs or any(ref not in lookup for ref in refs):
        return False
    facts = {}
    for ref in refs:
        row = lookup[ref]
        record = row['observation']
        if ((not unknown and record.get('execution') != 'ok') or record.get('scope') != task['scope']
                or record.get('window') != task['window'] or record.get('version') != task['version']):
            return False
        facts[row['request']['tool']] = record
    ctx = answer['bindings'][0] if len(answer.get('bindings', [])) == 1 else {}
    expected_subject = {'session': 'session', 'rule': 'rule', 'ws': 'session', 'source': 'channel',
                        'source_summary': 'channel', 'client': 'session', 'stream': 'session',
                        'registry': 'consumer', 'discovery': 'consumer', 'field_policy': 'rule'}
    points = {'session': 'session_runtime', 'rule': 'configuration_registry', 'ws': 'client_ws',
              'source': 'source_sender', 'source_summary': 'source_sender', 'client': 'client',
              'stream': 'source_sender', 'registry': 'control_plane', 'discovery': 'runtime_discovery',
              'field_policy': 'configuration_registry'}
    if any(rec.get('subject') != ctx.get(expected_subject[tool]) or
           rec.get('execution') == 'ok' and rec.get('observation_point') != points[tool]
           for tool, rec in facts.items()):
        return False
    d = {tool: rec['data'] for tool, rec in facts.items()}
    full = lambda tool: bool(facts.get(tool, {}).get('coverage', {}).get('complete') and
                             facts.get(tool, {}).get('coverage', {}).get('attested'))
    s, rule, source, ws = (d.get(t, {}) for t in ('session', 'rule', 'source', 'ws'))
    discovery = d.get('discovery', {})
    conflict = s.get('version_conflict') or discovery.get('version_conflict') or (
        s.get('effective_attested') and discovery.get('effective_attested') and
        s.get('effective_version') != discovery.get('effective_version'))
    effective = s.get('effective_attested') is True and not conflict
    label = answer['status']
    if unknown:
        observed_gap = any(rec.get('execution') != 'ok' for rec in facts.values())
        observed_gap |= any(not full(t) for t in ('source', 'source_summary', 'stream') if t in d)
        observed_gap |= bool(s and (not effective or rule and s.get('effective_version') != rule.get('declared_version')))
        observed_gap |= bool('ws' in d and (not ws.get('available') or not ws.get('observations', {}).get(ctx.get('channel'))))
        observed_gap |= bool('source_summary' in d and not d['source_summary'].get('exact_window'))
        return bool(answer.get('gaps') and observed_gap)
    if label == 'TARGET_MISMATCH':
        return bool(effective and rule and (rule.get('actual_device'), rule.get('actual_topic')) != (target['device'], target['topic']))
    if label == 'SOURCE_INACTIVE':
        a, b = task['window']['start'], task['window']['end']
        return bool(('source' in d and full('source') and source.get('complete') and
                     not any(a <= e['t'] < b for e in source['events'])) or
                    ('source_summary' in d and full('source_summary') and d['source_summary'].get('exact_window')
                     and d['source_summary'].get('complete') and d['source_summary']['count'] == 0))
    if label == 'SESSION_UNAVAILABLE':
        return s.get('state') == 'closed' and full('session')
    if label == 'OLD_CONTRACT_OBSERVED':
        versions = [x['effective_version'] for t, x in d.items() if t in ('session', 'discovery') and x.get('effective_attested')]
        return bool(rule and versions and len(set(versions)) == 1 and versions[0] != rule['declared_version'])
    if label == 'IDLE_RECONNECT_PATTERN':
        client, stream = d.get('client', {}), d.get('stream', {})
        times = sorted(stream.get('times', []))
        return bool(full('client') and full('stream') and stream.get('complete') and len(times) > 1
                    and max(times[i+1]-times[i] for i in range(len(times)-1)) > client.get('timeout', float('inf'))
                    and client.get('connections', 0) > 1 and client.get('reconnect_on_idle') and 'timed out' in client.get('errors', []))

    # Independent reconstruction of allowed observed content from cited earlier inputs.
    content_good = content_bad = 0
    if effective and rule and s.get('effective_version') == rule.get('declared_version') and source and ws.get('available'):
        allowed = rule.get('allowed_fields', [])
        if rule.get('has_exclusions'):
            if 'field_policy' not in d:
                return False
            allowed = d['field_policy']['allowed_fields']
        for sample in ws.get('observations', {}).get(ctx.get('channel'), []):
            if not task['window']['start'] <= sample['t'] < task['window']['end']:
                continue
            if (sample['device'], sample['topic']) != (target['device'], target['topic']):
                continue
            possibilities = []
            for event in source.get('events', []):
                if event['t'] > sample['t']:
                    continue
                expected = {}
                if s['mode'] in ('filtered', 'filtered+raw'):
                    expected['device_msg'] = {k: v for k, v in event['parsed'].items() if k in allowed}
                if s['mode'] in ('raw', 'filtered+raw'):
                    expected['device_raw'] = event['raw']
                possibilities.append(expected)
            observed = {k: v for k, v in sample.items() if k in ('device_msg', 'device_raw')}
            if sample['mode'] != s['mode'] or possibilities and observed not in possibilities:
                content_bad += 1
            elif possibilities and observed in possibilities:
                content_good += 1
    if label == 'CONTENT_VIOLATION':
        return content_bad > 0
    if label == 'OBSERVED_PASS_WITH_CONTROL_ERROR':
        return bool(d.get('registry', {}).get('has_503') and content_good and not content_bad)
    if label == 'OBSERVED_PASS':
        client, registry = d.get('client', {}), d.get('registry', {})
        activity = bool(source.get('events') or d.get('source_summary', {}).get('count', 0) > 0)
        return bool(content_good and not content_bad and activity and (full('source') or full('source_summary'))
                    and s.get('state') == 'open' and full('session')
                    and s.get('effective_version') == rule.get('declared_version')
                    and (rule.get('actual_device'), rule.get('actual_topic')) == (target['device'], target['topic'])
                    and client.get('connections') == 1 and not client.get('errors') and full('client')
                    and 'registry' in d and not registry.get('has_503'))
    return False
