"""Public observation semantics. No scenario labels, generator state or gold."""
from __future__ import annotations

GOALS = ('identity', 'activity', 'connection', 'contract', 'content', 'continuity', 'control', 'coverage')


def evaluate(facts, ctx, target, window):
    def data(tool):
        record = facts.get(tool, {})
        return record.get('data', {}) if record.get('execution') == 'ok' else None

    def complete(tool):
        record = facts.get(tool, {})
        return bool(record.get('coverage', {}).get('complete') and record.get('coverage', {}).get('attested')
                    and record.get('window', {}).get('start', float('inf')) <= window['start']
                    and record.get('window', {}).get('end', float('-inf')) >= window['end'])

    def out(state, tools=(), label=None, gap=None):
        return {'state': state, 'label': label,
                'evidence_refs': sorted({facts[t]['ref'] for t in tools if t in facts}),
                'gaps': [gap] if gap else []}

    def absent(tools):
        bad = [t for t in tools if t in facts and data(t) is None]
        if bad:
            return out('unknown', bad, gap='observation unavailable or failed: ' + ','.join(bad))
        return out('pending')

    s, r, ws, src, summary = (data(t) for t in ('session', 'rule', 'ws', 'source', 'source_summary'))
    client, stream, registry, discovery = (data(t) for t in ('client', 'stream', 'registry', 'discovery'))
    conflict = bool((s or {}).get('version_conflict') or (discovery or {}).get('version_conflict') or (
        s and discovery and s.get('effective_attested') and discovery.get('effective_attested') and
        s.get('effective_version') != discovery.get('effective_version')))
    result = {g: out('pending') for g in GOALS}
    if s is not None and r is not None:
        if not s.get('effective_attested') or conflict:
            result['identity'] = out('unknown', ['session', 'rule'], gap='effective subscription not attested')
        elif r.get('actual_device') != target['device'] or r.get('actual_topic') != target['topic']:
            result['identity'] = out('issue', ['session', 'rule'], 'TARGET_MISMATCH')
        else:
            result['identity'] = out('clear', ['session', 'rule'])
    else:
        result['identity'] = absent(['session', 'rule'])

    if s is not None:
        if s.get('state') == 'closed' and complete('session'):
            result['connection'] = out('issue', ['session'], 'SESSION_UNAVAILABLE')
        elif s.get('state') == 'open' and complete('session'):
            result['connection'] = out('clear', ['session'])
        else:
            result['connection'] = out('unknown', ['session'], gap='no complete session availability observation')
    else:
        result['connection'] = absent(['session'])

    if r is not None and (s is not None or discovery is not None):
        versions = set()
        used = ['rule']
        for tool, obj in [('session', s), ('discovery', discovery)]:
            if obj is not None and obj.get('effective_attested') and obj.get('effective_version'):
                versions.add(obj['effective_version'])
                used.append(tool)
        if len(versions) != 1 or conflict:
            result['contract'] = out('unknown', used, gap='effective version unavailable or conflicting')
        elif next(iter(versions)) != r['declared_version']:
            result['contract'] = out('issue', used, 'OLD_CONTRACT_OBSERVED')
        else:
            result['contract'] = out('clear', used)
    else:
        result['contract'] = absent(['session', 'rule'])

    activity = None
    if summary is not None and summary.get('exact_window'):
        if summary.get('count', 0) > 0:
            activity = out('clear', ['source_summary'])
        elif summary.get('count') == 0 and summary.get('complete') and complete('source_summary'):
            activity = out('issue', ['source_summary'], 'SOURCE_INACTIVE')
        else:
            activity = out('unknown', ['source_summary'], gap='sampled zero is not a complete zero observation')
    if src is not None:
        events = [e for e in src.get('events', []) if window['start'] <= e['t'] < window['end']]
        if events:
            activity = out('clear', ['source'])
        elif complete('source') and src.get('complete'):
            activity = out('issue', ['source'], 'SOURCE_INACTIVE')
        else:
            activity = out('unknown', ['source'], gap='source window coverage incomplete')
    result['activity'] = activity or absent(['source_summary', 'source'])

    needed = ['session', 'rule', 'ws', 'source']
    if all(data(t) is not None for t in needed):
        samples = ws.get('observations', {}).get(ctx['channel'], []) if ws.get('available') else []
        if not s.get('effective_attested') or conflict or s.get('effective_version') != r.get('declared_version'):
            result['content'] = out('unknown', needed, gap='content contract not attested')
        elif not samples:
            result['content'] = out('unknown', needed, gap='no qualifying target reception; finite silence is not a fault')
        else:
            allowed_fields = r.get('allowed_fields', [])
            if r.get('has_exclusions'):
                policy = data('field_policy')
                if policy is None:
                    result['content'] = absent(['field_policy'])
                    allowed_fields = None
                else:
                    allowed_fields = policy['allowed_fields']
                    needed.append('field_policy')
            if allowed_fields is not None:
                good, bad, unverifiable = 0, 0, 0
                for sample in samples:
                    # Bounds and identities are checked before interpreting content.
                    if not (window['start'] <= sample['t'] < window['end']) or (sample['device'], sample['topic']) != (target['device'], target['topic']):
                        continue
                    earlier = [e for e in src.get('events', []) if e['t'] <= sample['t']]
                    actual = {k: sample[k] for k in ('device_msg', 'device_raw') if k in sample}
                    expected = []
                    for e in earlier:
                        value = {}
                        if s['mode'] != 'raw':
                            value['device_msg'] = {k: v for k, v in e['parsed'].items() if k in allowed_fields}
                        if s['mode'] != 'filtered':
                            value['device_raw'] = e['raw']
                        expected.append(value)
                    if sample['mode'] != s['mode']:
                        bad += 1
                    elif not expected:
                        unverifiable += 1
                    elif actual in expected:
                        good += 1
                    else:
                        bad += 1
                if bad:
                    result['content'] = out('issue', needed, 'CONTENT_VIOLATION')
                elif good and not unverifiable:
                    result['content'] = out('clear', needed)
                else:
                    result['content'] = out('unknown', needed, gap='no earlier source witness for qualifying target sample')
    else:
        result['content'] = absent(needed)

    if client is not None:
        if client.get('connections') == 1 and not client.get('errors') and complete('client'):
            result['continuity'] = out('clear', ['client'])
        elif stream is not None:
            times = sorted(stream.get('times', []))
            gap = max((b-a for a, b in zip(times, times[1:])), default=None)
            if not stream.get('complete') or not complete('stream'):
                result['continuity'] = out('unknown', ['client', 'stream'], gap='merged source timeline not complete')
            elif (gap is not None and gap > client.get('timeout', float('inf')) and client.get('reconnect_on_idle')
                  and client.get('connections', 0) > 1 and 'timed out' in client.get('errors', [])):
                result['continuity'] = out('issue', ['client', 'stream'], 'IDLE_RECONNECT_PATTERN')
            else:
                result['continuity'] = out('unknown', ['client', 'stream'], gap='observations do not establish idle reconnect pattern')
        else:
            result['continuity'] = absent(['stream'])
    else:
        result['continuity'] = absent(['client'])

    if registry is not None:
        if not registry.get('has_503'):
            result['control'] = out('clear', ['registry'])
        elif result['content']['state'] == 'clear':
            result['control'] = out('issue', ['registry'] + needed, 'OBSERVED_PASS_WITH_CONTROL_ERROR')
        elif result['content']['state'] == 'unknown':
            result['control'] = out('unknown', ['registry'] + needed, gap='503 does not establish target delivery failure')
    else:
        result['control'] = absent(['registry'])

    coverage_tools = ['session', 'rule', 'ws']
    source_tool = 'source' if src is not None else 'source_summary'
    coverage_tools.append(source_tool)
    if all(data(t) is not None for t in coverage_tools):
        if not ws.get('available') or not s.get('effective_attested') or conflict or not complete(source_tool):
            result['coverage'] = out('unknown', coverage_tools, gap='required observation unavailable, partial or effective contract unknown')
        else:
            result['coverage'] = out('clear', coverage_tools)
    else:
        result['coverage'] = absent(coverage_tools)
    return result


def conclusion(states, exhausted=False):
    # Reporting an observed pattern does not assert exclusive physical root cause.
    for goal in GOALS:
        record = states[goal]
        if record['state'] == 'issue':
            return dict(record, status=record['label'], complete=True)
    if all(s['state'] == 'clear' for s in states.values()):
        return {'status': 'OBSERVED_PASS', 'complete': True, 'state': 'clear',
                'evidence_refs': sorted({ref for s in states.values() for ref in s['evidence_refs']}), 'gaps': []}
    return {'status': 'UNKNOWN', 'complete': exhausted,
            'state': 'unknown', 'evidence_refs': sorted({ref for s in states.values() for ref in s['evidence_refs']}),
            'gaps': sorted({gap for s in states.values() for gap in s['gaps']}) or ['investigation incomplete']}
