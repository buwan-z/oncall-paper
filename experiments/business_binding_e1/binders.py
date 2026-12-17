"""Three binding implementations. No evaluation labels or deployment oracle here."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

KEYS = ('application', 'rule', 'channel', 'device', 'session', 'consumer')


def normalize(rows, task):
    """Shared output contract, not an alternative binding algorithm."""
    complete, gaps = {}, []
    for row in rows:
        missing = [k for k in KEYS if not row.get(k)]
        start = max(task['window']['start'], row.get('opened', float('-inf')))
        closed = row.get('closed')
        end = min(task['window']['end'], closed if closed is not None else float('inf'))
        # An out-of-window candidate is retained as a gap, not silently repaired.
        if start >= end:
            missing.append('lifecycle_overlap')
        if missing:
            gaps.append({'missing': missing, 'partial': {k: row.get(k) for k in KEYS}})
            continue
        binding = {k: row[k] for k in KEYS}
        binding['window'] = {'start': start, 'end': end}
        complete[json.dumps(binding, sort_keys=True)] = binding
    bindings = [complete[k] for k in sorted(complete)]
    status = 'UNKNOWN' if gaps or not bindings else 'RESOLVED' if len(bindings) == 1 else 'AMBIGUOUS'
    return {'status': status, 'bindings': bindings, 'gaps': gaps}


def filters(graph, task):
    a = task['anchors']
    exact_device = next((n for n in graph['nodes'] if n['scope'] == task['scope']
                         and n['kind'] == 'Device' and n['id'] == a.get('device')), None)
    return {'app': a['app'], 'device': a['device'], 'topic': a['topic'],
            'declared_device': exact_device['name'] if exact_device else a['device'],
            'session': a.get('session'), 'consumer': a.get('consumer_instance'),
            'app_ns': a.get('app_namespace'), 'dev_ns': a.get('device_namespace', a.get('namespace')),
            'scope': task['scope'], 'start': task['window']['start'], 'end': task['window']['end']}


class ConstrainedGraph:
    def __init__(self, graph, namespace=True, lifecycle=True):
        self.data = graph
        self.nodes = {n['id']: n for n in graph['nodes']}
        self.adjacency = {}
        for e in graph['edges']:
            s, d = self.nodes.get(e['start']), self.nodes.get(e['end'])
            if s and d and s['scope'] == d['scope'] == e['scope']:
                self.adjacency.setdefault((s['id'], e['type']), []).append(d)
        self.namespace = namespace
        self.lifecycle = lifecycle

    def links(self, node, relation, kind):
        return [n for n in self.adjacency.get((node['id'], relation), []) if n['kind'] == kind] if node else []

    def bind(self, task):
        f = filters(self.data, task)
        apps = [n for n in self.nodes.values() if n['scope'] == f['scope'] and n['kind'] == 'Application'
                and f['app'] in (n['id'], n['name'])
                and (not self.namespace or not f['app_ns'] or n['attrs'].get('namespace') == f['app_ns'])]
        rows = []
        for app in apps:
            for rule in self.links(app, 'HAS_RULE', 'SubscriptionRule'):
                if rule['attrs'].get('device_name') != f['declared_device'] or rule['attrs'].get('device_topic') != f['topic']:
                    continue
                sessions = [s for s in self.links(app, 'HAS_SESSION', 'ConsumerSession')
                            if any(r['id'] == rule['id'] for r in self.links(s, 'CAPTURES_RULE', 'SubscriptionRule'))]
                had_sessions = bool(sessions)
                if f['session']:
                    sessions = [s for s in sessions if f['session'] in (s['id'], s['name'])]
                if self.lifecycle:
                    sessions = [s for s in sessions if s['attrs'].get('opened_elapsed', float('-inf')) < f['end']
                                and (s['attrs'].get('closed_elapsed') is None or s['attrs']['closed_elapsed'] > f['start'])]
                if had_sessions and not sessions:
                    continue
                for channel in self.links(rule, 'SELECTS', 'DataChannel') or [None]:
                    if channel and (channel['attrs'].get('device_topic') != f['topic']
                                    or channel['attrs'].get('device_name') != f['declared_device']):
                        continue
                    devices = self.links(channel, 'FOR_DEVICE', 'Device')
                    # Missing mapping stays unknown; explicit nonmatching mapped objects are filtered out.
                    if devices:
                        devices = [d for d in devices if f['device'] in (d['id'], d['name'])
                                   and (not self.namespace or not f['dev_ns'] or d['attrs'].get('namespace') == f['dev_ns'])]
                        if not devices:
                            continue
                    for device in devices or [None]:
                        for session in sessions or [None]:
                            consumers = self.links(session, 'HANDLED_BY', 'Instance')
                            if consumers and f['consumer']:
                                consumers = [i for i in consumers if f['consumer'] in (i['id'], i['name'])]
                                if not consumers:
                                    continue
                            for consumer in consumers or [None]:
                                objects = (app, rule, channel, device, session, consumer)
                                row = {k: n['id'] if n else None for k, n in zip(KEYS, objects)}
                                row.update(opened=session['attrs'].get('opened_elapsed', float('-inf')) if session else float('-inf'),
                                           closed=session['attrs'].get('closed_elapsed') if session else None)
                                rows.append(row)
        return normalize(rows, task)


class RelationalSQL:
    """Independent SQL JOIN over identical graph facts, including partial paths."""
    def __init__(self, graph):
        self.data = graph
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
        CREATE TABLE nodes(id TEXT PRIMARY KEY,kind TEXT,name TEXT,scope TEXT,attrs TEXT);
        CREATE TABLE edges(src TEXT,dst TEXT,kind TEXT,scope TEXT);
        CREATE INDEX edge_start ON edges(src,kind);
        CREATE VIEW valid_edges AS SELECT e.* FROM edges e
          JOIN nodes s ON s.id=e.src AND s.scope=e.scope
          JOIN nodes d ON d.id=e.dst AND d.scope=e.scope;
        CREATE VIEW session_rules AS SELECT hs.src AS app,cr.dst AS rule,s.id AS session
          FROM valid_edges hs JOIN nodes s ON hs.dst=s.id AND s.kind='ConsumerSession'
          JOIN valid_edges cr ON cr.src=s.id AND cr.kind='CAPTURES_RULE'
          WHERE hs.kind='HAS_SESSION';
        ''')
        self.db.executemany('INSERT INTO nodes VALUES(?,?,?,?,?)',
                            [(n['id'], n['kind'], n['name'], n['scope'], json.dumps(n['attrs'])) for n in graph['nodes']])
        self.db.executemany('INSERT INTO edges VALUES(?,?,?,?)',
                            [(e['start'], e['end'], e['type'], e['scope']) for e in graph['edges']])

    def bind(self, task):
        rows = self.db.execute('''
        SELECT a.id AS application,r.id AS rule,c.id AS channel,d.id AS device,
               s.id AS session,i.id AS consumer,
               COALESCE(json_extract(s.attrs,'$.opened_elapsed'),-1e300) AS opened,
               json_extract(s.attrs,'$.closed_elapsed') AS closed
        FROM nodes a
        JOIN valid_edges ar ON ar.src=a.id AND ar.kind='HAS_RULE'
        JOIN nodes r ON r.id=ar.dst AND r.kind='SubscriptionRule'
        LEFT JOIN valid_edges rc ON rc.src=r.id AND rc.kind='SELECTS'
        LEFT JOIN nodes c ON c.id=rc.dst AND c.kind='DataChannel'
        LEFT JOIN valid_edges cd ON cd.src=c.id AND cd.kind='FOR_DEVICE'
        LEFT JOIN nodes d ON d.id=cd.dst AND d.kind='Device'
        LEFT JOIN session_rules sr ON sr.app=a.id AND sr.rule=r.id
        LEFT JOIN nodes s ON s.id=sr.session
        LEFT JOIN valid_edges si ON si.src=s.id AND si.kind='HANDLED_BY'
        LEFT JOIN nodes i ON i.id=si.dst AND i.kind='Instance'
        WHERE a.kind='Application' AND a.scope=:scope AND (a.id=:app OR a.name=:app)
          AND (:app_ns IS NULL OR json_extract(a.attrs,'$.namespace')=:app_ns)
          AND json_extract(r.attrs,'$.device_name')=:declared_device
          AND json_extract(r.attrs,'$.device_topic')=:topic
          AND (c.id IS NULL OR (json_extract(c.attrs,'$.device_topic')=:topic
                               AND json_extract(c.attrs,'$.device_name')=:declared_device))
          AND (d.id IS NULL OR ((d.id=:device OR d.name=:device)
                               AND (:dev_ns IS NULL OR json_extract(d.attrs,'$.namespace')=:dev_ns)))
          AND (s.id IS NULL OR ((:session IS NULL OR s.id=:session OR s.name=:session)
                 AND COALESCE(json_extract(s.attrs,'$.opened_elapsed'),-1e300)<:end
                 AND (json_extract(s.attrs,'$.closed_elapsed') IS NULL
                      OR json_extract(s.attrs,'$.closed_elapsed')>:start)))
          AND (i.id IS NULL OR :consumer IS NULL OR i.id=:consumer OR i.name=:consumer)
        ''', filters(self.data, task)).fetchall()
        return normalize([dict(r) for r in rows], task)

    def close(self):
        self.db.close()


class FrozenMVP:
    def __init__(self, graph):
        path = Path(__file__).resolve().parents[1] / 'sop_graph_mvp/engine.py'
        spec = importlib.util.spec_from_file_location('frozen_sop_engine', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.graph = module.Graph(graph)

    def bind(self, task):
        result = self.graph.ground(task['scope'], task['anchors'], task['window'])
        rows = []
        for ctx in result['contexts']:
            session = self.graph.obj(ctx, 'session')
            consumers = self.graph.links(session['id'], 'HANDLED_BY', task['scope']) if session else []
            consumers = [n for n in consumers if n['kind'] == 'Instance']
            target = task['anchors'].get('consumer_instance')
            if target:
                consumers = [n for n in consumers if target in (n['id'], n['name'])]
            for consumer in consumers or [None]:
                row = {k: ctx.get(k) for k in KEYS}
                row.update(consumer=consumer['id'] if consumer else None,
                           opened=session['attrs'].get('opened_elapsed', float('-inf')) if session else float('-inf'),
                           closed=session['attrs'].get('closed_elapsed') if session else None)
                rows.append(row)
        return normalize(rows, task)


METHODS = {
    'frozen_mvp': FrozenMVP,
    'constrained_graph': ConstrainedGraph,
    'relational_sql': RelationalSQL,
    'graph_without_namespace': lambda g: ConstrainedGraph(g, namespace=False),
    'graph_without_lifecycle': lambda g: ConstrainedGraph(g, lifecycle=False),
}
