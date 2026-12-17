"""Freeze source-separated graph and public replay datasets. No diagnostic gold is inferred here."""
from __future__ import annotations
import copy,hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PILOT=ROOT.parent/'delivery_semantics_pilot'
HISTORY=Path('/home/buwan/JN-problem/mapper多通道问题/DataStub_v0.3.6辅助资料/results/0.3.5诊断/results/summary.json')

def dump(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def sid(s):return 'scope-'+hashlib.sha256(s.encode()).hexdigest()[:12]
def node(scope,kind,name,attrs=None,fc='configuration',source='controlled_fixture'):
 return dict(id=f'{scope}/{kind}/{name}',kind=kind,name=name,scope=scope,fact_class=fc,source=source,attrs=attrs or {})
def edge(scope,start,end,typ,fc='configuration',source='controlled_fixture'):
 return dict(scope=scope,start=start,end=end,type=typ,fact_class=fc,source=source)
allnodes=[];alledges=[];datasets={};origins=[];scope_by_run={}
for run in ['run02','run03','run04']:
 p=PILOT/'captures'/run;scope=sid('capture-'+run);scope_by_run[run]=scope
 events=json.loads((p/'events.json').read_text());ledger=json.loads((p/'source_ledger.json').read_text());registry=json.loads((p/'registry_requests.json').read_text());meta=json.loads((p/'metadata.json').read_text())
 origins.append({'scope':scope,'kind':'historical_real_docker_capture','source_path':str(p),'files':{name:hashlib.sha256((p/name).read_bytes()).hexdigest() for name in ['events.json','source_ledger.json','registry_requests.json','metadata.json']},'observed_at':meta['started_utc']})
 nodes=[];edges=[]
 def add(kind,name,attrs=None,fc='configuration'):
  n=node(scope,kind,name,attrs,fc,'historical_controlled_capture');nodes.append(n);return n['id']
 role_instances={}
 for role in ['producer','consumer','registry']:
  c=add('Component',role,{'role':role},'declaration')
  if role!='registry':
   i=add('Instance',role,{'role':role,'identity_source':'dedicated_harness_container'},'observed');role_instances[role]=i;edges.append(edge(scope,i,c,'INSTANCE_OF','observed'))
 devices={d:add('Device',d,{'identity_origin':'source_simulator'},'observed') for d in ['d0','d1']}
 channels={d:add('DataChannel',d+'/event_tick',{'device_name':d,'device_topic':'event_tick'},'configuration') for d in devices}
 for d,ch in channels.items():
  edges.append(edge(scope,ch,devices[d],'FOR_DEVICE'));edges.append(edge(scope,ch,role_instances['producer'],'PRODUCER_CANDIDATE','inferred','controlled_harness_recipe'))
 seen={};rules={};apps={}
 for r in registry:
  for sub in r.get('response',[]):
   k=(sub['app_id'],sub['device_name'],sub['device_topic'])
   if k in seen:continue
   seen[k]=sub;app=sub['app_id']
   if app not in apps:apps[app]=add('Application',app,{'app_id':app},'inferred')
   rid=add('SubscriptionRule',app+'/'+sub['device_name']+'/'+sub['device_topic'],dict(sub,declared_config_basis='first captured registry record; static-window assumption',observed_at=r['elapsed']),'observed');rules[k]=rid
   edges.append(edge(scope,apps[app],rid,'HAS_RULE','observed'));edges.append(edge(scope,rid,channels[sub['device_name']],'SELECTS','configuration'))
 for e in events:
  if e['kind']!='opened':continue
  app=e['app_id'];ses=add('ConsumerSession',e['session'],{'app_id':app,'opened_elapsed':e['elapsed'],'mode':e['mode_at_open'],'closed_elapsed':next((x['elapsed'] for x in events if x['kind']=='read_end' and x['session']==e['session']),None),'static_contract_assumed':e['session']!='cf-epoch1','effective_rule_basis':'controlled_static_contract_assumption_not_runtime_version' if e['session']!='cf-epoch1' else 'unknown_actual_cached_version'},'observed')
  edges.append(edge(scope,apps[app],ses,'HAS_SESSION','observed'));edges.append(edge(scope,ses,role_instances['consumer'],'HANDLED_BY','observed','dedicated_harness_endpoint'))
  for (a,d,t),r in rules.items():
   if a==app:edges.append(edge(scope,ses,r,'CAPTURES_RULE','inferred' if e['session']=='cf-epoch1' else 'configuration'))
 allnodes+=nodes;alledges+=edges
 datasets[scope]={'source_kind':'historical_real_capture_replay','events':events,'source_ledger':ledger,'registry_requests':registry,'client':None,'available_tools':['ground','rule','session','ws','source','registry','related_rules']}
# Import historical cluster graph without fabricating session mappings or mixing live capture scopes.
with zipfile.ZipFile(ROOT.parents[1]/'研究复现资料.zip') as z:
 raw=z.read('c1_c2_pilot/inputs/snapshot.json');snap=json.loads(raw)
cs=sid('cluster-frozen-20261026');mapping={n['id']:f"{cs}/{n['id']}" for n in snap['nodes']}
for n in snap['nodes']:
 fc='declaration' if n.get('source')=='architecture' else 'configuration' if n['kind']=='SubscriptionRule' else 'observed'
 allnodes.append(dict(id=mapping[n['id']],kind=n['kind'],name=n['name'],scope=cs,fact_class=fc,source='frozen_cluster_20261026',attrs={k:v for k,v in n.items() if k not in ['id','kind','name','producer_addresses','registrations']}))
for e in snap['edges']:
 category=e.get('category','');fc='inferred' if 'infer' in category or 'rule' in category else 'declaration' if 'architecture' in category else 'configuration' if 'config' in category else 'observed'
 alledges.append(edge(cs,mapping[e['start']],mapping[e['end']],e['type'],fc,'frozen_cluster_20261026'))
for n in list(allnodes):
 if n['scope']!=cs or n['kind']!='SubscriptionRule':continue
 app=n['attrs'].get('app_id')
 if not app:continue
 aid=f'{cs}/Application/{app}'
 if not any(a['id']==aid for a in allnodes):allnodes.append(node(cs,'Application',app,{'app_id':app},'inferred','frozen_subscription_app_id'))
 alledges.append(edge(cs,aid,n['id'],'HAS_RULE','configuration','frozen_subscription_app_id'))
origins.append({'scope':cs,'kind':'frozen_cluster_metadata_not_live','zip_member':'c1_c2_pilot/inputs/snapshot.json','sha256':hashlib.sha256(raw).hexdigest(),'frozen_date':'2026-10-26'})
datasets[cs]={'source_kind':'frozen_cluster_metadata_only','events':[],'source_ledger':[],'registry_requests':[],'client':None,'available_tools':['ground','rule','related_rules']}
# Historical controlled client experiment: preserve real values and clearly mark constructed mapping.
hist=json.loads(HISTORY.read_text());hist_scopes={}
for variant in ['original','continue_on_idle']:
 scope=sid('historical-client-'+variant);hist_scopes[variant]=scope
 app='demo_client';device='sensor0';nodes=[];edges=[]
 for kind,name,attrs,fc in [('Application',app,{},'inferred'),('Device',device,{},'inferred'),('DataChannel','sensor0/event_tick',{'device_name':device,'device_topic':'event_tick'},'inferred'),('SubscriptionRule','client_rule',{'app_id':app,'device_name':device,'device_topic':'event_tick','data_mode':'filtered','device_fields':['sequence']},'inferred'),('ConsumerSession','client-session',{'app_id':app,'opened_elapsed':0,'mode':'filtered','static_contract_assumed':True,'effective_rule_basis':'history_based_reconstructed_contract'},'inferred')]:nodes.append(node(scope,kind,name,attrs,fc,'history_based_mapping_reconstruction'))
 ids={n['kind']:n['id'] for n in nodes}
 for a,b,t in [('Application','SubscriptionRule','HAS_RULE'),('SubscriptionRule','DataChannel','SELECTS'),('DataChannel','Device','FOR_DEVICE'),('Application','ConsumerSession','HAS_SESSION'),('ConsumerSession','SubscriptionRule','CAPTURES_RULE')]:edges.append(edge(scope,ids[a],ids[b],t,'inferred','history_based_mapping_reconstruction'))
 # Same historical client subscribed both sources; these identities/edges are reconstructed.
 d2=node(scope,'Device','sensor1',{},'inferred','history_based_mapping_reconstruction');c2=node(scope,'DataChannel','sensor1/event_tick',{'device_name':'sensor1','device_topic':'event_tick'},'inferred','history_based_mapping_reconstruction');r2=node(scope,'SubscriptionRule','client_rule_sensor1',{'app_id':app,'device_name':'sensor1','device_topic':'event_tick','data_mode':'filtered','device_fields':['sequence']},'inferred','history_based_mapping_reconstruction');nodes.extend([d2,c2,r2]);edges.extend([edge(scope,ids['Application'],r2['id'],'HAS_RULE','inferred'),edge(scope,r2['id'],c2['id'],'SELECTS','inferred'),edge(scope,c2['id'],d2['id'],'FOR_DEVICE','inferred'),edge(scope,ids['ConsumerSession'],r2['id'],'CAPTURES_RULE','inferred')])
 allnodes+=nodes;alledges+=edges
 v=hist['variants'][variant]
 datasets[scope]={'supported_history_window':{'start':0,'end':11},'source_kind':'historical_controlled_client_observations_with_reconstructed_graph','events':[],'source_ledger':[],'registry_requests':[], 'history_source':[dict(t=s['t'],device='sensor0' if s['device']=='gnss' else 'sensor1',seq=s['seq']) for s in hist['source']], 'client':{'receive_timeout_seconds':2,'reconnect_on_idle':variant=='original','parameter_source':'historical_diagnostic_document_parameter_not_summary_measurement','connections':v['connections'],'receive_errors':v['receive_errors'],'received_samples':[['sensor0' if d=='gnss' else 'sensor1',s] for d,s in v['received_samples']],'max_message_gap_seconds':v['max_message_gap_seconds']},'available_tools':['ground','session','source','client']}
 origins.append({'timeout_parameter_document':str(HISTORY.parents[1]/'原因分析.md'),'timeout_parameter_document_sha256':hashlib.sha256((HISTORY.parents[1]/'原因分析.md').read_bytes()).hexdigest(),'scope':scope,'kind':'historical_client_experiment_with_reconstructed_graph','source_path':str(HISTORY),'source_sha256':hashlib.sha256(HISTORY.read_bytes()).hexdigest(),'variant':variant,'mapping_note':'application/rule/session identity reconstructed; source timing, connection/error/sample observations copied'})
# Mechanical synthetic uncertain effective configuration, isolated graph copy.
ss=sid('synthetic-unknown-effective-mode');base=scope_by_run['run02'];rename={n['id']:n['id'].replace(base,ss) for n in allnodes if n['scope']==base}
for n in list(allnodes):
 if n['scope']==base:
  c=copy.deepcopy(n);c['id']=rename[n['id']];c['scope']=ss;c['source']='synthetic_fixture';
  if c['kind']=='ConsumerSession':c['attrs']['static_contract_assumed']=False;c['attrs']['effective_rule_basis']='unknown_actual_cached_version'
  allnodes.append(c)
for e in list(alledges):
 if e['scope']==base:alledges.append(dict(e,scope=ss,start=rename[e['start']],end=rename[e['end']],source='synthetic_fixture',fact_class='inferred'))
datasets[ss]=copy.deepcopy(datasets[base]);datasets[ss]['source_kind']='synthetic_config_uncertainty_on_historical_capture';origins.append({'scope':ss,'kind':'synthetic_config_uncertainty','derived_from_scope':base})
# Public tasks: id kept only in the outer evaluation wrapper, not passed to planner.
tasks=[]
def task(tid,scope,symptoms,app,device='d0',topic='event_tick',session=None,phase='normal',safe=True):
 anchors={'app':app,'device':device,'topic':topic}
 if session:anchors['session']=session
 boundaries=[e for e in datasets[scope]['events'] if e['kind']=='phase_started']
 bounds=next(({'start':b['elapsed'],'end':boundaries[i+1]['elapsed'] if i+1<len(boundaries) else b['elapsed']+1} for i,b in enumerate(boundaries) if b['phase']==phase),{'start':0,'end':11})
 public={'scope':scope,'symptoms':symptoms,'anchors':anchors,'window':bounds,'tool_budget':10,'available_tools':datasets[scope]['available_tools']}
 tasks.append({'id':tid,'llm_safe':safe,'source_kind':datasets[scope]['source_kind'],'public':public})
task('M01',scope_by_run['run02'],['fields_mode'],'a',session='a-epoch0')
task('M02',scope_by_run['run03'],['fields_mode'],'left',session='left-epoch0')
task('M03',scope_by_run['run04'],['fields_mode'],'a',session='a-epoch0')
task('M04',scope_by_run['run02'],['no_update'],'nf','d1',session='nf-epoch0')
task('M05',scope_by_run['run02'],['no_update'],'nf',session='nf-epoch0',phase='registry503')
task('M06',hist_scopes['original'],['intermittent'],'demo_client','sensor0',session='client-session',phase='historical_window')
task('M07',hist_scopes['continue_on_idle'],['intermittent'],'demo_client','sensor0',session='client-session',phase='historical_window')
task('M08',ss,['fields_mode'],'a',session='a-epoch0')
task('M09',cs,['no_update'],'app_location','gnss','event_on_full_rmc',safe=False)
# Shared SOP vocabulary. Branches are interpreted from observed public values/claims.
steps={
 'ground':dict(tool='ground',variables=['scope','anchors'],requires=[],provides=['grounded'],cost=1,priority=0),
 'rule':dict(tool='rule',variables=['rule'],requires=['grounded'],provides=['rule_read'],cost=1,priority=10),
 'session':dict(tool='session',variables=['session'],requires=['grounded'],provides=['session_read'],cost=1,priority=20),
 'ws':dict(tool='ws',variables=['session','channel'],requires=['session_read'],provides=['ws_read'],cost=2,priority=30,branches=[{'when':{'sample_count':0},'note':'finite silence does not prove fault; obtain source and preserve unknown'}]),
 'source':dict(tool='source',variables=['channel'],requires=['grounded'],provides=['source_read'],cost=2,priority=40),
 'registry':dict(tool='registry',variables=['channel'],requires=['grounded'],provides=['registry_read'],cost=1,priority=50,branches=[{'when':{'has_503':True},'note':'control error is separate from actual delivery'}]),
 'client':dict(tool='client',variables=['session'],requires=['session_read'],provides=['client_read'],cost=1,priority=35),
 'related_rules':dict(tool='related_rules',variables=['channel'],requires=['rule_read'],provides=['related_rules_read'],cost=1,priority=60)}
for key,title,symptoms,order,goals in [('no_update','目标数据不更新',['no_update'],['ground','rule','session','ws','source','registry'],['delivery','control_context']),('intermittent','间歇接收与重连',['intermittent'],['ground','session','ws','source','client','registry'],['continuity']),('fields_mode','字段或模式不符合',['fields_mode'],['ground','rule','session','ws','source','related_rules'],['delivery'])]:
 sop={'id':key,'title':title,'variables':{'scope':'required','app':'Application','device':'Device','topic':'DataChannel','session':'ConsumerSession optional; missing remains unknown'},'applicability':{'symptoms_any':symptoms},'goals':[{'id':goal,'required_provides':{'delivery':['rule_read','session_read','ws_read','source_read'],'control_context':['registry_read'],'continuity':['session_read','source_read','client_read']}[goal]} for goal in goals],'source':['DataStub interface 0.3.5','0.3.6 implementation and historical diagnostics; human-authored SOP v1'],'steps':[]}
 for i,name in enumerate(order):sop['steps'].append(dict(id=name,order=i,applicability={},prerequisites=steps[name]['requires'],tool=steps[name]['tool'],variables=steps[name]['variables'],provides=steps[name]['provides'],branches=steps[name].get('branches',[]),source=sop['source'],cost=steps[name]['cost'],priority=steps[name]['priority']))
 if key=='fields_mode':
  for step in sop['steps']:
   if step['id']=='related_rules':step['applicability']={'activated':True}
   if step['id']=='source':step['branches'].append({'when':{'derived_status':'CONTENT_VIOLATION'},'activate_steps':['related_rules'],'add_requirements':['related_rules_read'],'note':'content counterexample warrants checking configured sibling rules; does not prove internal root cause'})
 dump(ROOT/'sops'/f'{key}.json',sop)
dump(ROOT/'graph/business_graph.json',{'nodes':allnodes,'edges':alledges,'schema':{'node_kinds':['Component','Instance','Node','Device','DataChannel','SubscriptionRule','Application','ConsumerSession'],'fact_classes':['declaration','configuration','inferred','observed'],'no_cross_scope_grounding':True}})
dump(ROOT/'fixtures/datasets.json',datasets);dump(ROOT/'fixtures/tasks.json',tasks);dump(ROOT/'fixtures/source_manifest.json',{'origins':origins,'task_traceability':[{'id':t['id'],'scope':t['public']['scope'],'window':t['public']['window'],'source_kind':t['source_kind']} for t in tasks]})
print(json.dumps({'nodes':len(allnodes),'edges':len(alledges),'scopes':len(datasets),'tasks':len(tasks),'sops':3}))
