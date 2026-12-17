"""Executable graph grounding, dependency planning and source-separated replay tools.
No task ID, file path, hidden label or reference answer enters Planner or interpret.
"""
from __future__ import annotations
import copy,hashlib,json,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def load(p):return json.loads(Path(p).read_text())
def stable(x):return json.dumps(x,ensure_ascii=False,sort_keys=True)
def take(rows,n=6):return rows if len(rows)<=n else rows[:n//2]+rows[-n//2:]

class Graph:
 def __init__(self,data):
  self.nodes={n['id']:n for n in data['nodes']};self.edges=data['edges']
 def links(self,start,kind,scope):
  return [self.nodes[e['end']] for e in self.edges if e['start']==start and e['type']==kind and e['scope']==scope and e['end'] in self.nodes and self.nodes[e['end']]['scope']==scope and self.nodes.get(start,{}).get('scope')==scope]
 def ground(self,scope,anchors,window=None):
  apps=[n for n in self.nodes.values() if n['scope']==scope and n['kind']=='Application' and (n['name']==anchors.get('app') or n['id']==anchors.get('app'))]
  if anchors.get('app_namespace'):apps=[n for n in apps if n['attrs'].get('namespace')==anchors['app_namespace']]
  result=[];gaps=[]
  if len(apps)>1:return {'contexts':[],'gaps':['ambiguous Application name; require namespace or exact ID'],'scope':scope}
  for app in apps:
   rules=self.links(app['id'],'HAS_RULE',scope)
   for rule in rules:
    a=rule['attrs']
    if anchors.get('device') and a.get('device_name')!=anchors['device']:continue
    if anchors.get('topic') and a.get('device_topic')!=anchors['topic']:continue
    channels=self.links(rule['id'],'SELECTS',scope)
    sessions=self.links(app['id'],'HAS_SESSION',scope)
    if anchors.get('session'):sessions=[s for s in sessions if s['name']==anchors['session'] or s['id']==anchors['session']]
    sessions=[s for s in sessions if any(r['id']==rule['id'] for r in self.links(s['id'],'CAPTURES_RULE',scope))]
    if window:sessions=[s for s in sessions if s['attrs'].get('opened_elapsed',float('-inf'))<window['end'] and (s['attrs'].get('closed_elapsed') is None or s['attrs']['closed_elapsed']>window['start'])]
    if anchors.get('consumer_instance'):sessions=[s for s in sessions if any(i['name']==anchors['consumer_instance'] or i['id']==anchors['consumer_instance'] for i in self.links(s['id'],'HANDLED_BY',scope))]
    for ch in channels or [None]:
     devs=self.links(ch['id'],'FOR_DEVICE',scope) if ch else []
     namespace=anchors.get('device_namespace',anchors.get('namespace'))
     if namespace:devs=[d for d in devs if d.get('namespace',d['attrs'].get('namespace'))==namespace]
     for ses in sessions or [None]:
      ctx={'scope':scope,'application':app['id'],'rule':rule['id'],'channel':ch['id'] if ch else None,'session':ses['id'] if ses else None,'device':devs[0]['id'] if len(devs)==1 else None}
      ctx['binding_id']=hashlib.sha256(stable(ctx).encode()).hexdigest()[:12]
      ctx['gaps']=[k+' mapping unavailable/ambiguous' for k in ['channel','session','device'] if not ctx[k]]
      result.append(ctx)
  if not apps:gaps.append('Application anchor missing or ambiguous in requested scope')
  if not result:gaps.append('no rule/channel binding under requested anchors')
  return {'contexts':result,'gaps':gaps,'scope':scope,'fact_notice':'configuration/derived edges do not prove live delivery'}
 def obj(self,ctx,key):
  n=self.nodes.get(ctx.get(key));return n if n and n['scope']==ctx['scope'] else None

class ReplayTools:
 costs={'ground':1,'rule':1,'session':1,'ws':2,'source':2,'registry':1,'client':1,'related_rules':1}
 def __init__(self,graph,datasets):self.graph=graph;self.datasets=datasets;self.cache={};self.calls=[]
 def invalidate(self,scope,tools):
  removed=[k for k,v in self.cache.items() if v['scope']==scope and v['tool'] in tools]
  for k in removed:del self.cache[k]
  return len(removed)
 def call(self,tool,ctx,task,version='v1'):
  scope=task['scope'];key=stable([scope,tool,ctx,task['anchors'] if tool=='ground' else None,task['window'],version]);started=time.perf_counter()
  if key in self.cache:
   answer=copy.deepcopy(self.cache[key]['payload']);self.calls.append({'tool':tool,'scope':scope,'bindings':ctx,'window':task['window'],'cache_hit':True,'leaf_cost':0,'elapsed_seconds':time.perf_counter()-started});return answer
  if tool not in task['available_tools']:raise ValueError('tool unavailable; planners must not knowingly call it')
  if ctx and ctx['scope']!=scope:raise ValueError('cross-scope binding rejected')
  data=self.datasets[scope];start,end=task['window']['start'],task['window']['end'];inside=lambda t:start<=t<end;g=self.graph
  payload={'provenance':'controlled_capture_replay' if data['events'] else 'historical_client_observations_with_constructed_graph' if 'history_source' in data else 'frozen_metadata_only','scope':scope}
  if tool=='ground':payload.update(g.ground(scope,task['anchors'],task['window']))
  else:
   rule=g.obj(ctx,'rule');ses=g.obj(ctx,'session');ch=g.obj(ctx,'channel')
   if tool=='rule':
    payload.update(rule=rule['attrs'] if rule else None,effective=bool(ses and ses['attrs'].get('static_contract_assumed')),fact_class=rule['fact_class'] if rule else None)
   elif tool=='session':payload.update(session=ses['attrs'] if ses else None,session_name=ses['name'] if ses else None,fact_class=ses['fact_class'] if ses else None)
   elif tool=='ws':
    events=[dict(e['message'],_observed_elapsed=e['elapsed']) for e in data['events'] if e['kind']=='snapshot' and e['session']==ses['name'] and inside(e['elapsed'])] if ses else []
    observed=take(events);payload.update(observations=observed,sample_count=len(events),projection='first/last up to six snapshots; same projection for every method')
   elif tool=='source':
    if 'history_source' in data:
     if task['window']!=data.get('supported_history_window',{'start':0,'end':11}):payload.update(timing_samples=[],reason='historical aggregate only supports its complete frozen window')
     else:
      allowed_devices={r['attrs'].get('device_name') for r in g.links(ses['id'],'CAPTURES_RULE',scope)} if ses else set()
      payload.update(timing_samples=[x for x in data['history_source'] if x['device'] in allowed_devices],stream_scope='whole_session',subscribed_devices=sorted(allowed_devices),history_mapping='identities reconstructed; timing and sequences historical observations')
    else:
     if not ch:payload.update(source_ledger=[],reason='no channel binding')
     else:
      device,topic=ch['attrs']['device_name'],ch['attrs']['device_topic']
      ws_events=[e['message'] for e in data['events'] if e['kind']=='snapshot' and ses and e['session']==ses['name'] and inside(e['elapsed'])]
      seqs={i.get('device_msg',i.get('device_raw',{})).get('sequence') for m in take(ws_events) for i in m.get('data',[]) if isinstance(i.get('device_msg',i.get('device_raw',{})),dict)}
      rows=[s for s in data['source_ledger'] if s['device_name']==device and s['device_topic']==topic and s.get('send_started',s['elapsed'])<end]
      selected=[s for s in rows if s['parsed'].get('sequence') in seqs]
      payload.update(source_ledger=[{k:v for k,v in s.items() if k!='phase'} for s in (selected if selected else take([x for x in rows if inside(x.get('send_started',x['elapsed']))]))],total_attempts_before_window_end=len(rows),send_times=[s.get('send_started',s['elapsed']) for s in rows if inside(s.get('send_started',s['elapsed']))],projection='earlier source witnesses for projected WS; if no witness, only in-window attempts')
   elif tool=='registry':
    rows=[r for r in data['registry_requests'] if inside(r['elapsed'])];payload.update(requests=[{'elapsed':r['elapsed'],'path':r['path'],'status':r['status']} for r in rows],has_503=any(r['status']==503 for r in rows))
   elif tool=='client':payload.update(policy_and_events=data.get('client') if task['window']==data.get('supported_history_window',task['window']) else None)
   elif tool=='related_rules':
    rules=[]
    for n in g.nodes.values():
     if n['scope']==scope and n['kind']=='SubscriptionRule' and ch and any(x['id']==ch['id'] for x in g.links(n['id'],'SELECTS',scope)):rules.append(n['attrs'])
    payload.update(configured_rules=rules,note='configuration candidates only, not actual publication traces')
  self.cache[key]={'scope':scope,'tool':tool,'payload':copy.deepcopy(payload)}
  self.calls.append({'tool':tool,'scope':scope,'bindings':ctx,'window':task['window'],'version':version,'cache_hit':False,'leaf_cost':self.costs[tool],'elapsed_seconds':time.perf_counter()-started,'payload':copy.deepcopy(payload)})
  return payload

def filter_fields(source,patterns):
 import re
 pats=[p.strip() for p in patterns if p.strip()];inc=[p for p in pats if not p.startswith('!')] or ['*'];exc=[p[1:] for p in pats if p.startswith('!')]
 match=lambda k,p:re.fullmatch(re.escape(p).replace(r'\*','.*'),k,re.DOTALL) is not None
 return {k:v for k,v in source.items() if any(match(k,p) for p in inc) and not any(match(k,p) for p in exc)}

def interpret(ctx,facts,symptoms):
 """Shared public semantics. No access to environment ID, gold or hidden fault."""
 claims=[];gaps=[];delivery='UNKNOWN';continuity='UNKNOWN';evidence=[]
 r=facts.get('rule',{});s=facts.get('session',{});ws=facts.get('ws',{});src=facts.get('source',{})
 if ctx.get('gaps'):return {'status':'UNKNOWN','claims':[],'gaps':ctx['gaps'],'used_evidence':[],'localization':'UNKNOWN'}
 if all(t in facts for t in ['rule','session','ws','source']):
  rule=r.get('rule');session=s.get('session');bad=[];good=0;local=0
  if not rule or not session or not r.get('effective'):gaps.append('effective session rule not established')
  else:
   dev,topic,mode=rule['device_name'],rule['device_topic'],session['mode']
   for m in ws.get('observations',[]):
    if m.get('error'):local+=1;continue
    if m.get('app_id')!=rule['app_id']:bad.append('wrong application identity');continue
    for item in m.get('data',[]):
     if (item.get('device_name'),item.get('device_topic'))!=(dev,topic):continue
     if item.get('device_status')=='missing':continue
     if item.get('device_status')=='error':local+=1;continue
     if item.get('device_status')!='ok':continue
     if item.get('data_mode')!=mode:bad.append('observed mode differs from confirmed session target');continue
     allowed=[]
     for x in src.get('source_ledger',[]):
      if x.get('send_started',float('-inf'))>m.get('_observed_elapsed',float('inf')):continue
      a={}
      if mode!='raw':a['device_msg']=filter_fields(x['parsed'],rule.get('device_fields',[]))
      if mode!='filtered':a['device_raw']=x['raw']
      allowed.append(a)
     observed={k:item[k] for k in ['device_msg','device_raw'] if k in item}
     if allowed and observed not in allowed:bad.append('content incompatible with allowed fields/mode and earlier source witnesses')
     elif allowed:good+=1
   if bad:delivery='CONTENT_VIOLATION';claims.append({'kind':'content_mismatch','evidence':list(dict.fromkeys(bad)),'localization':'not established; no intermediate trace'})
   elif local:delivery='LOCAL_ERROR';claims.append({'kind':'explicit_local_error','count':local})
   elif good:delivery='OBSERVED_PASS';claims.append({'kind':'observed_content_compatible','items':good,'scope':'projected samples only; no latest or reliability guarantee'})
   else:gaps.append('no qualifying target sample; silence/missing is not proof of failure')
  evidence+=['rule','session','ws','source']
 if all(t in facts for t in ['session','source','client']):
  client=facts['client'].get('policy_and_events')
  if client:
   groups={}
   for item in src.get('timing_samples',[]):groups.setdefault(item['device'],[]).append(item['t'])
   intervals=[b-a for times in groups.values() for a,b in zip(times,times[1:])]
   merged=sorted(item['t'] for item in src.get('timing_samples',[]));merged_gaps=[b-a for a,b in zip(merged,merged[1:])]
   timeout=client.get('receive_timeout_seconds');errors=client.get('receive_errors',[])
   if merged_gaps and timeout and max(merged_gaps)>timeout and client.get('reconnect_on_idle') and client.get('connections',0)>1 and any('timed out' in e['message'] for e in errors):
    continuity='IDLE_RECONNECT_PATTERN';claims.append({'kind':'idle_timeout_reconnect_pattern','merged_activity_gaps':merged_gaps,'per_device_intervals_supplement':intervals,'timeout':timeout,'connections':client['connections'],'limitation':'observed historical client timeout/reconnection pattern, not a source-gap-only or end-to-end code root cause proof'})
   elif client.get('connections')==1 and not errors:
    continuity='NO_RECONNECT_OBSERVED';claims.append({'kind':'single_connection_in_historical_window','samples':len(client.get('received_samples',[]))})
   evidence+=['session','source','client']
 if facts.get('registry',{}).get('has_503'):claims.append({'kind':'control_plane_503_observed','data_delivery_failure_does_not_follow':True})
 if 'intermittent' in symptoms:status=continuity
 else:status=delivery
 if status=='OBSERVED_PASS' and facts.get('registry',{}).get('has_503'):status='OBSERVED_PASS_WITH_CONTROL_ERROR'
 return {'status':status,'claims':claims,'gaps':list(dict.fromkeys(gaps)),'used_evidence':sorted(set(evidence)),'localization':'UNKNOWN'}

class Planner:
 def __init__(self,graph,tools,sops,method):
  if method not in ['full_sop','parameterized_rule_sop','graph_sop']:raise ValueError(method)
  self.graph=graph;self.tools=tools;self.sops=sops;self.method=method;self.reset()
 def reset(self):
  self.state={};self.derived={};self.trace=[];self.derivation_recomputations=0;self.activated={};self.extra_requirements={};self.steps={};self.goal_tokens=set()
 def relevant(self,task):return [s for s in self.sops if set(s['applicability']['symptoms_any'])&set(task['symptoms'])]
 def done_tokens(self,facts,steps):return {p for step in steps.values() if step['tool'] in facts for p in step['provides']}|set(steps.get('ground',{}).get('provides',[]))
 def apply_result(self,ctx,tool,payload,task,step=None):
  bid=ctx['binding_id'];self.state.setdefault(bid,{})[tool]=payload
  self.derived[bid]=interpret(ctx,self.state[bid],task['symptoms']);self.derivation_recomputations+=1
  triggered=[];self.activated[bid]=set();self.extra_requirements[bid]=set()
  completed=[st for st in self.steps.values() if st['tool'] in self.state[bid]] or ([step] if step else [])
  for completed_step in completed:
   for branch in completed_step.get('branches',[]):
    public=dict(self.state[bid][completed_step['tool']],derived_status=self.derived[bid]['status'])
    if all(public.get(k)==v for k,v in branch['when'].items()):
     self.activated[bid].update(branch.get('activate_steps',[]));self.extra_requirements[bid].update(branch.get('add_requirements',[]));triggered.append(branch)
  return triggered
 def guard(self,condition,ctx,facts,derived):
  if not condition:return True
  if 'all' in condition:return all(self.guard(x,ctx,facts,derived) for x in condition['all'])
  if 'any' in condition:return any(self.guard(x,ctx,facts,derived) for x in condition['any'])
  if 'not' in condition:return not self.guard(condition['not'],ctx,facts,derived)
  if condition.get('activated') is True:return condition.get('_step') in self.activated.get(ctx['binding_id'],set())
  if 'status_in' in condition:return derived.get('status') in condition['status_in']
  if 'facts_has' in condition:return all(x in facts for x in condition['facts_has'])
  raise ValueError('unsupported SOP applicability condition')
 def ready(self,task,contexts,steps):
  actions=[];blocked=[]
  for ctx in contexts:
   facts=self.state.get(ctx['binding_id'],{});done=self.done_tokens(facts,steps)
   for step in steps.values():
    tool=step['tool']
    if tool=='ground' or tool in facts:continue
    condition=step.get('applicability',{});condition=dict(condition,_step=step['id']) if condition.get('activated') else condition
    if not self.guard(condition,ctx,facts,self.derived.get(ctx['binding_id'],{})):continue
    if tool not in task['available_tools']:blocked.append({'step':step['id'],'reason':'known unavailable tool','binding':ctx['binding_id']});continue
    missing=[v for v in step['variables'] if v not in ['scope','anchors'] and not ctx.get(v)]
    prerequisites=[p for p in step['prerequisites'] if p not in done]
    if missing or prerequisites:blocked.append({'step':step['id'],'missing_bindings':missing,'missing_prerequisites':prerequisites,'binding':ctx['binding_id']});continue
    actions.append({'step':step,'context':ctx})
  return actions,blocked
 def enough(self,task,contexts):
  if not contexts:return False
  return all((self.goal_tokens|self.extra_requirements.get(ctx['binding_id'],set()))<=self.done_tokens(self.state.get(ctx['binding_id'],{}),self.steps) for ctx in contexts)
 def needed_closure(self,ctx,steps):
  missing=(self.goal_tokens|self.extra_requirements.get(ctx['binding_id'],set()))-self.done_tokens(self.state.get(ctx['binding_id'],{}),steps)
  needed=set();pending=set(missing)
  while pending:
   token=pending.pop()
   for sid,step in steps.items():
    if token in step['provides'] and sid not in needed:
     needed.add(sid);pending.update(p for p in step['prerequisites'] if p not in self.done_tokens(self.state.get(ctx['binding_id'],{}),steps))
  return needed
 def select(self,actions,steps):
  if self.method=='full_sop':return min(actions,key=lambda a:(a['step']['order'],a['context']['binding_id']))
  if self.method=='parameterized_rule_sop':return min(actions,key=lambda a:(a['step']['priority'],a['context']['binding_id']))
  def score(a):
   step=a['step'];needed=self.needed_closure(a['context'],steps)
   benefit=(3 if step['id'] in needed else 0)+sum(bool(set(step['provides'])&set(s['prerequisites'])) for sid,s in steps.items() if sid in needed)
   return (-(benefit/max(step['cost'],.01)),step['priority'],a['context']['binding_id'])
  return min(actions,key=score)
 def setup(self,task):
  self.reset();selected=self.relevant(task);self.steps={step['id']:step for sop in selected for step in sop['steps']};self.goal_tokens={p for sop in selected for goal in sop.get('goals',[]) for p in goal['required_provides']};return selected
 def run(self,task):
  started=time.perf_counter();start_calls=len(self.tools.calls);selected=self.setup(task);steps=self.steps;blocked=[]
  if task['tool_budget']<=0 or 'ground' not in steps or 'ground' not in task['available_tools']:
   return {'method':self.method,'status':'UNKNOWN','gaps':['grounding unavailable or tool budget exhausted'],'trace':[],'conclusions':[],'contexts':[],'tool_trace':[],'facts':{},'leaf_calls':0,'leaf_cost':0,'cache_hits':0,'elapsed_seconds':time.perf_counter()-started}
  ground=self.tools.call('ground',None,task);contexts=[]
  for original in ground['contexts']:
   ctx=copy.deepcopy(original);ctx['window']=task['window'];ctx['binding_id']=hashlib.sha256(stable({k:v for k,v in ctx.items() if k!='binding_id'}).encode()).hexdigest()[:12];contexts.append(ctx)
  self.trace.append({'action':'ground','provides':steps['ground']['provides'],'contexts':contexts,'gaps':ground['gaps']})
  for _ in range(task['tool_budget']-1):
   if self.method!='full_sop' and self.enough(task,contexts):break
   actions,blocked=self.ready(task,contexts,steps)
   if not actions:break
   action=self.select(actions,steps);step,ctx=action['step'],action['context'];payload=self.tools.call(step['tool'],ctx,task)
   branches=self.apply_result(ctx,step['tool'],payload,task,step)
   self.trace.append({'action':step['tool'],'binding':ctx['binding_id'],'prerequisites':step['prerequisites'],'provides':step['provides'],'triggered_branches':branches,'derived_changed_for':[ctx['binding_id']]})
  conclusions=[dict(binding_id=ctx['binding_id'],**self.derived.get(ctx['binding_id'],{'status':'UNKNOWN','claims':[],'gaps':ctx['gaps'],'localization':'UNKNOWN'})) for ctx in contexts]
  calls=self.tools.calls[start_calls:]
  return {'method':self.method,'selected_sops':[s['id'] for s in selected],'contexts':contexts,'conclusions':conclusions,'gaps':ground['gaps'],'blocked':blocked,'trace':self.trace,'tool_trace':calls,'leaf_calls':sum(not c['cache_hit'] for c in calls),'leaf_cost':sum(c['leaf_cost'] for c in calls),'cache_hits':sum(c['cache_hit'] for c in calls),'derivation_recomputations':self.derivation_recomputations,'elapsed_seconds':time.perf_counter()-started,'facts':copy.deepcopy(self.state),'status':aggregate(conclusions)}

def aggregate(conclusions):
 statuses=[c['status'] for c in conclusions]
 if len(set(statuses))==1 and statuses:return statuses[0]
 if 'CONTENT_VIOLATION' in statuses:return 'CONTENT_VIOLATION'
 return 'UNKNOWN'

def environment():return Graph(load(ROOT/'graph/business_graph.json')),load(ROOT/'fixtures/datasets.json'),[load(p) for p in sorted((ROOT/'sops').glob('*.json'))]
