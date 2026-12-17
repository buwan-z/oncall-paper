"""Independent graph/SQLite joins over identical public facts."""
from __future__ import annotations

import sqlite3
import json

from common import KEYS, encoded


def normalize(rows):
    unique = {encoded(r): r for r in rows}
    return [unique[k] for k in sorted(unique)]


def graph_bind(graph, task, target, constrained=True):
    nodes = {n['id']: n for n in graph['nodes']}
    edges = {}
    for e in graph['edges']:
        a, b = nodes.get(e['start']), nodes.get(e['end'])
        if a and b and a['scope'] == b['scope'] == e['scope'] == task['scope']:
            edges.setdefault((a['id'], e['type']), []).append(b)

    def links(n, relation, kind):
        return [x for x in edges.get((n['id'], relation), []) if x['kind'] == kind] if n else []

    rows = []
    for app in nodes.values():
        if app['scope'] != task['scope'] or app['kind'] != 'Application' or app['name'] != task['anchors']['app']:
            continue
        if constrained and app['attrs'].get('namespace') != task['anchors']['namespace']:
            continue
        for rule in links(app, 'HAS_RULE', 'SubscriptionRule'):
            if rule['attrs']['device_name'] != target['device'] or rule['attrs']['topic'] != target['topic']:
                continue
            for channel in links(rule, 'SELECTS', 'DataChannel') or [None]:
                if constrained and channel and (channel['attrs'].get('device_name') != target['device'] or channel['attrs'].get('topic') != target['topic']):
                    continue
                for device in links(channel, 'FOR_DEVICE', 'Device') or [None]:
                    if constrained and device and (device['name'] != target['device'] or device['attrs']['namespace'] != task['anchors']['namespace']):
                        continue
                    for session in links(app, 'HAS_SESSION', 'ConsumerSession') or [None]:
                        if constrained and session:
                            attrs = session['attrs']
                            if attrs['opened'] >= task['window']['end'] or (attrs.get('closed') is not None and attrs['closed'] <= task['window']['start']):
                                continue
                            if not any(x['id'] == rule['id'] for x in links(session, 'CAPTURES_RULE', 'SubscriptionRule')):
                                continue
                        for consumer in links(session, 'HANDLED_BY', 'Instance') or [None]:
                            values = (app, rule, channel, device, session, consumer)
                            rows.append({k: n['id'] if n else None for k, n in zip(KEYS, values)})
    return normalize(rows)


class SQLBinder:
    def __init__(self, graph):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          CREATE TABLE n(id TEXT PRIMARY KEY,kind TEXT,name TEXT,scope TEXT,attrs TEXT);
          CREATE TABLE e(src TEXT,dst TEXT,kind TEXT,scope TEXT);
          CREATE VIEW valid AS SELECT e.* FROM e JOIN n a ON a.id=e.src AND a.scope=e.scope
            JOIN n b ON b.id=e.dst AND b.scope=e.scope;
        ''')
        self.db.executemany('INSERT INTO n VALUES(?,?,?,?,?)',
            [(n['id'], n['kind'], n['name'], n['scope'], json.dumps(n['attrs'])) for n in graph['nodes']])
        self.db.executemany('INSERT INTO e VALUES(?,?,?,?)',
            [(e['start'], e['end'], e['type'], e['scope']) for e in graph['edges']])

    def bind(self, task, target):
        rows = self.db.execute('''
          SELECT a.id application,r.id rule,c.id channel,d.id device,s.id session,i.id consumer
          FROM n a JOIN valid ar ON ar.src=a.id AND ar.kind='HAS_RULE'
          JOIN n r ON r.id=ar.dst AND r.kind='SubscriptionRule'
          LEFT JOIN valid rc ON rc.src=r.id AND rc.kind='SELECTS'
          LEFT JOIN n c ON c.id=rc.dst AND c.kind='DataChannel'
          LEFT JOIN valid cd ON cd.src=c.id AND cd.kind='FOR_DEVICE'
          LEFT JOIN n d ON d.id=cd.dst AND d.kind='Device'
          LEFT JOIN valid ass ON ass.src=a.id AND ass.kind='HAS_SESSION'
          LEFT JOIN n s ON s.id=ass.dst AND s.kind='ConsumerSession'
          LEFT JOIN valid si ON si.src=s.id AND si.kind='HANDLED_BY'
          LEFT JOIN n i ON i.id=si.dst AND i.kind='Instance'
          WHERE a.kind='Application' AND a.scope=:scope AND a.name=:app
            AND json_extract(a.attrs,'$.namespace')=:ns
            AND json_extract(r.attrs,'$.device_name')=:device
            AND json_extract(r.attrs,'$.topic')=:topic
            AND (c.id IS NULL OR (json_extract(c.attrs,'$.device_name')=:device AND json_extract(c.attrs,'$.topic')=:topic))
            AND (d.id IS NULL OR (d.name=:device AND json_extract(d.attrs,'$.namespace')=:ns))
            AND (s.id IS NULL OR (json_extract(s.attrs,'$.opened')<:end
              AND (json_extract(s.attrs,'$.closed') IS NULL OR json_extract(s.attrs,'$.closed')>:start)
              AND EXISTS(SELECT 1 FROM valid cr WHERE cr.src=s.id AND cr.dst=r.id AND cr.kind='CAPTURES_RULE')))
        ''', {'scope': task['scope'], 'app': task['anchors']['app'], 'ns': task['anchors']['namespace'],
              'device': target['device'], 'topic': target['topic'], **task['window']}).fetchall()
        return normalize([dict(r) for r in rows])

    def close(self):
        self.db.close()
