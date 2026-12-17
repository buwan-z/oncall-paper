"""Deployment-first synthetic interventions and conservative historical replay.

Reference labels are prescribed before runtime execution. No binder/planner import.
"""
import copy
import random
from pathlib import Path

from common import ROOT, REPO, dump, load, digest, file_sha, request_key

FAMILIES = ('session_ambiguity', 'missing_handler', 'unknown_contract', 'chained_gaps')
CONDITIONS = ('sufficient', 'unavailable', 'stale', 'conflicting', 'wrong_scope', 'capability_missing')


def make_case(family, condition, count, outcome, seed):
    rng = random.Random(f'active-loop/v1/{family}/{condition}/{count}/{outcome}/{seed}')
    uid = lambda: 'n-'+f'{rng.getrandbits(96):024x}'
    scope, app, client, device = [uid() for _ in range(4)]
    sessions, consumers = [uid() for _ in range(count)], [uid() for _ in range(count)]
    versions = [uid(), uid()]
    chosen = rng.randrange(count)
    window = {'start': 10., 'end': 20.}
    task = {'scope': scope, 'epoch': 'capture-epoch-1', 'window': window,
            'application': app, 'client': client, 'device': device, 'topic': 'event_tick',
            'goal': 'field_verdict', 'description': '核验指定客户端在本窗口收到的设备消息字段是否符合实际生效订阅。',
            'available_tools': ['resolve_client', 'resolve_handler', 'resolve_contract', 'read_samples']}

    def node(ident, kind, **attrs):
        return {'id': ident, 'kind': kind, 'scope': scope, 'attrs': attrs}

    nodes = [node(app, 'Application', name='app', namespace='tenant'), node(client, 'Client', application=app),
             node(device, 'Device', name='sensor')]
    nodes += [node(s, 'ConsumerSession', application=app, opened=0., closed=None) for s in sessions]
    nodes += [node(c, 'Instance', role='consumer') for c in consumers]
    nodes += [node(versions[0], 'RuleVersion', application=app, device=device, topic='event_tick',
                   mode='filtered', allowed_fields=['sequence', 'white']),
              node(versions[1], 'RuleVersion', application=app, device=device, topic='event_tick',
                   mode='filtered', allowed_fields=['sequence', 'black'])]
    identities = {n['id']: n for n in nodes}
    envelope = {'scope': scope, 'epoch': task['epoch'], 'window': window,
                'execution': 'ok', 'complete': True, 'attested': True, 'fact_class': 'observed',
                'source_kind': 'synthetic_runtime_observation'}

    def assertion(subject, relation, values):
        return dict(copy.deepcopy(envelope), subject=subject, relation=relation, objects=list(values))

    snapshots = []
    for i,s in enumerate(sessions):
        if family not in ('missing_handler', 'chained_gaps') or i != chosen:
            snapshots.append(assertion(s, 'HANDLED_BY', [consumers[i]]))
        if family not in ('unknown_contract', 'chained_gaps') or i != chosen:
            snapshots.append(assertion(s, 'EFFECTIVE_RULE', [versions[0]]))
    if family not in ('session_ambiguity', 'chained_gaps'):
        snapshots.append(assertion(client, 'ATTACHED_TO', [sessions[chosen]]))
    # The present-day declaration deliberately differs from the runtime contract.
    declared = assertion(app, 'DECLARES_RULE', [versions[1]])
    declared['fact_class'] = 'configuration'
    snapshots.append(declared)
    missing_node = consumers[chosen] if family in ('missing_handler', 'chained_gaps') else None
    initial_nodes = [n for n in nodes if n['id'] != missing_node]
    public = {'task': task, 'graph': {'nodes': initial_nodes, 'assertions': snapshots}}
    backend = {}

    def query(tool, **params):
        return {'tool': tool, 'scope': scope, 'epoch': task['epoch'], 'window': window, 'params': params}

    def response(request, record):
        value = dict(copy.deepcopy(envelope), request=copy.deepcopy(request), **record)
        backend[request_key(request)] = {'request': request, 'response': value}

    req = query('resolve_client', client=client, application=app)
    response(req, {'assertion': assertion(client, 'ATTACHED_TO', [sessions[chosen]]),
                   'nodes': [identities[sessions[chosen]]]})
    for i,s in enumerate(sessions):
        req = query('resolve_handler', session=s)
        response(req, {'assertion': assertion(s, 'HANDLED_BY', [consumers[i]]), 'nodes': [identities[consumers[i]]]})
        req = query('resolve_contract', session=s, consumer=consumers[i], device=device, topic='event_tick')
        response(req, {'assertion': assertion(s, 'EFFECTIVE_RULE', [versions[0]]), 'nodes': [identities[versions[0]]]})
        req = query('read_samples', session=s, consumer=consumers[i], device=device, topic='event_tick')
        fields = ['sequence', 'white'] if outcome == 'compatible' else ['sequence', 'black']
        # Distractors have opposite observations: querying a convenient candidate
        # cannot safely substitute for identifying the user's actual client.
        if i != chosen:
            fields = ['sequence', 'black'] if outcome == 'compatible' else ['sequence', 'white']
        response(req, {'samples': [{'t': 15., 'device': device, 'topic': 'event_tick', 'mode': 'filtered',
                                   'fields': fields, 'fields_complete': True}]})
    required = {'session_ambiguity': 'resolve_client', 'missing_handler': 'resolve_handler',
                'unknown_contract': 'resolve_contract', 'chained_gaps': 'resolve_contract'}.get(family)
    if required:
        key = next(k for k,v in backend.items() if v['request']['tool'] == required
                   and v['request']['params'].get('session', sessions[chosen]) == sessions[chosen])
        item = backend[key]
        if condition == 'capability_missing':
            task['available_tools'].remove(required)
        elif condition == 'unavailable':
            item['response'] = dict(envelope, request=item['request'], execution='unavailable', complete=False, attested=False)
        elif condition in ('stale', 'wrong_scope'):
            field, value = ('epoch', 'old-epoch') if condition == 'stale' else ('scope', 'different-scope')
            item['response'][field] = value
            item['response']['assertion'][field] = value
        elif condition == 'conflicting':
            if required == 'resolve_client':
                extra = sessions[(chosen+1)%count]
            elif required == 'resolve_handler':
                extra = consumers[(chosen+1)%count]
            else:
                extra = versions[1]
            item['response']['assertion']['objects'].append(extra)
            item['response']['nodes'].append(identities[extra])
    sufficient = condition == 'sufficient' or family == 'complete_control'
    expected_label = ('FIELDS_COMPATIBLE' if outcome == 'compatible' else 'FIELD_VIOLATION') if sufficient else 'UNKNOWN'
    actual = {'session': sessions[chosen], 'consumer': consumers[chosen], 'contract': versions[0]}
    # Independently prescribe the final observable binding including retained conflicts.
    final = {k: [v] for k,v in actual.items()}
    if not sufficient:
        failed_slot = {'resolve_client':'session','resolve_handler':'consumer','resolve_contract':'contract'}[required]
        final[failed_slot] = list(item['response']['assertion']['objects']) if condition == 'conflicting' else (
            list(sessions) if failed_slot == 'session' else [])
        if failed_slot == 'session':
            final['consumer'], final['contract'] = [], []
        elif failed_slot == 'consumer':
            final['contract'] = []
    rng.shuffle(initial_nodes)
    rng.shuffle(snapshots)
    cid = 'case-'+digest([family, condition, count, outcome, seed])[:16]
    meta = {'family': family, 'condition': condition, 'candidates': count, 'outcome': outcome,
            'split': 'development' if seed == 17 else 'evaluation', 'seed': seed,
            'source_kind': 'synthetic_mechanism', 'required_tool': required,
            'independent_incident_count': 0}
    gold = {'status': expected_label, 'actual': actual, 'observable_candidates': final,
            'sufficient': sufficient, 'required_tool': required,
            'expected_fields': ['sequence','white'] if outcome == 'compatible' else ['sequence','black'],
            'allowed_fields': ['sequence','white'], 'basis': 'deployment specification before graph masking, plus declared evidence intervention'}
    return cid, public, backend, gold, meta


def historical_case(run, session_name):
    """Captured observations only; never fabricate effective cached versions."""
    folder = REPO/'experiments/delivery_semantics_pilot/captures'/run
    events, metadata = load(folder/'events.json'), load(folder/'metadata.json')
    opening = next(e for e in events if e['kind']=='opened' and e['session']==session_name)
    observations = [e for e in events if e['kind']=='snapshot' and e['session']==session_name]
    # Choose one real observation, preserving its scope and time.
    observed = next(e for e in observations if any(i.get('device_name')=='d0' and i.get('device_status')=='ok' for i in e['message'].get('data',[])))
    scope = 'capture-'+run
    app,client,device = f'{scope}/app/{opening["app_id"]}', f'{scope}/reader/{session_name}', f'{scope}/device/d0'
    ses,consumer = f'{scope}/session/{session_name}', f'{scope}/container/{metadata["containers"][1]}'
    window={'start':observed['elapsed']-.01,'end':observed['elapsed']+.01}
    task={'scope':scope,'epoch':scope,'window':window,'application':app,'client':client,'device':device,
          'topic':'event_tick','goal':'field_verdict','description':'核验历史捕获中指定读取连接的字段。',
          'available_tools':['resolve_client','resolve_handler','resolve_contract','read_samples']}
    env={'scope':scope,'epoch':scope,'window':window,'execution':'ok','complete':True,'attested':True,
         'fact_class':'observed','source_kind':'historical_harness_replay'}
    def node(i,k,**attrs):return {'id':i,'kind':k,'scope':scope,'attrs':attrs}
    nodes=[node(app,'Application'),node(client,'Client',application=app),node(device,'Device'),
           node(ses,'ConsumerSession',application=app,opened=opening['elapsed'],closed=None)]
    public={'task':task,'graph':{'nodes':nodes,'assertions':[]}}
    backend={}
    def put(tool,params,**payload):
        req={'tool':tool,'scope':scope,'epoch':scope,'window':window,'params':params}
        backend[request_key(req)]={'request':req,'response':dict(env,request=req,**payload)}
    put('resolve_client',{'client':client,'application':app},assertion=dict(env,subject=client,relation='ATTACHED_TO',objects=[ses]),nodes=[nodes[-1]])
    consumer_node=node(consumer,'Instance',role='consumer')
    put('resolve_handler',{'session':ses},assertion=dict(env,subject=ses,relation='HANDLED_BY',objects=[consumer]),nodes=[consumer_node])
    put('resolve_contract',{'session':ses,'consumer':consumer,'device':device,'topic':'event_tick'},
        missing_requirement='capture records desired mode at opening, not verified effective runtime contract')
    key=next(k for k,v in backend.items() if v['request']['tool']=='resolve_contract')
    backend[key]['response'].update(execution='unavailable',complete=False,attested=False)
    item=next(i for i in observed['message']['data'] if i['device_name']=='d0' and i.get('device_status')=='ok')
    put('read_samples',{'session':ses,'consumer':consumer,'device':device,'topic':'event_tick'},
        samples=[{'t':observed['elapsed'],'device':device,'topic':'event_tick','mode':item['data_mode'],
                  'fields':sorted(item.get('device_msg',{})),'fields_complete':True}])
    gold={'status':'UNKNOWN','actual':{'session':ses,'consumer':consumer,'contract':None},
          'observable_candidates':{'session':[ses],'consumer':[consumer],'contract':[]},'sufficient':False,
          'required_tool':'resolve_contract','basis':'No verified effective cached configuration in capture; desired config cannot substitute.'}
    meta={'family':'historical_effective_contract_gap','condition':'unavailable','candidates':1,
          'outcome':'unknown','split':'historical','source_kind':'historical_replay_with_reconstructed_client_mapping',
          'independent_incident_count':0,'source_run':run,
          'provenance':{'connection_event':opening,'source_files':[
              {'path':str((folder/name).relative_to(REPO)),'sha256':file_sha(folder/name)} for name in ('events.json','metadata.json')]}}
    return 'history-'+run+'-'+session_name,public,backend,gold,meta


def main():
    if (ROOT/'FREEZE.json').exists():raise SystemExit('Frozen experiment: rebuild only in a new version directory.')
    public,backend,gold,index={},{},{},{}
    def add(row):
        cid,p,b,g,m=row;public[cid]=p;backend[cid]=b;gold[cid]=g;index[cid]=m
    for seed in (17,83):
        for count in (2,4):
            for outcome in ('compatible','violation'):
                for family in FAMILIES:
                    for condition in CONDITIONS:add(make_case(family,condition,count,outcome,seed))
                add(make_case('complete_control','sufficient',count,outcome,seed))
    for run in ('run02','run03','run04'):
        for session in ('cf-epoch0','cf-epoch1'):add(historical_case(run,session))
    for name,value in [('public_cases',public),('backend',backend),('gold',gold),('index',index)]:
        dump(ROOT/'fixtures'/f'{name}.json',value)
    dump(ROOT/'ORIGINAL_MANIFEST.json',load('/tmp/active_binding_original.json'))
    print({'synthetic':200,'historical':6,'total':len(public),'network_calls':0})


if __name__=='__main__':main()
