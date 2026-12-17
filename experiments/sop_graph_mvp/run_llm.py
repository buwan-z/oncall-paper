"""Actual network model comparison. No mock fallback, no automatic retry/answer selection.
Three planners share one final model; ReAct freely chooses tools after shared grounding.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,time
from pathlib import Path
from engine import ROOT,environment,load,stable,Planner,ReplayTools,aggregate
from llm_adapter import RealLLM
METHODS=['full_sop','parameterized_rule_sop','graph_sop']
FINAL_IDS=['M01','M02','M04','M05','M06','M08']
REACT_IDS=['M01','M02','M04','M06']
STATUSES=['CONTENT_VIOLATION','OBSERVED_PASS','OBSERVED_PASS_WITH_CONTROL_ERROR','UNKNOWN','LOCAL_ERROR','IDLE_RECONNECT_PATTERN','NO_RECONNECT_OBSERVED']
BASE='''你是设备发布订阅链路的证据判读助手。所有工具是离线受控数据回放，不是当前线上状态。配置/架构不证明实际交付，字段允许集以已明确会话静态契约为准。缺少会话实际生效规则、missing或有限时间无数据均需保留UNKNOWN。PUBSUB允许丢弃与合并，不要求逐条到达/最新源序号。看到数据和HTTP503可同时成立。historical_client数据是历史受控客户端实验，图映射重构，2秒参数是历史说明，不是summary实测；合并源活动空档和实际timed out/多次连接可支持IDLE_RECONNECT_PATTERN，不能证明完整链路代码根因。所有情形localization都填UNKNOWN，禁止编造中间trace。仅按实际观察输出，理由简短。不读取或猜测场景ID/gold。'''

def public_graph(graph,task):
 scope=task['scope'];anchors=task['anchors'];seeds={n['id'] for n in graph.nodes.values() if n['scope']==scope and n['name'] in [anchors.get('app'),anchors.get('session')]}
 ids=set(seeds)
 for _ in range(3):
  for e in graph.edges:
   if e['scope']==scope and ((e['start'] in ids) or (e['end'] in ids)):
    # Namespace/Node/whole-cluster traversal is not needed for these control tasks.
    for nid in [e['start'],e['end']]:
     n=graph.nodes.get(nid)
     if n and n['scope']==scope and n['kind'] not in ['Node']:ids.add(nid)
 nodes=[{'id':n['id'],'kind':n['kind'],'name':n['name'],'scope':scope,'fact_class':n['fact_class'],'attrs':n['attrs']} for n in graph.nodes.values() if n['id'] in ids]
 edges=[{k:e[k] for k in ['start','end','type','scope','fact_class']} for e in graph.edges if e['start'] in ids and e['end'] in ids and e['scope']==scope]
 return {'nodes':nodes,'edges':edges,'notice':'target scope only; static contract assumptions are not observed effective version IDs'}

def public_evidence(result):
 # Do not transmit deterministic verdict, claims, derived branches or hypothesis labels.
 return [{'tool':r['tool'],'bindings':r['bindings'],'window':r['window'],'payload':r.get('payload',{'cache_reuse':True})} for r in result['tool_trace']]

def save(path,rows,model,started):
 data={'experiment':'real LLM on historical offline tool replay, not live incident diagnosis','request_budget':60,'planned_maximum':46,'final_tasks':FINAL_IDS,'react_tasks':REACT_IDS,'max_tokens':900,'wall_seconds':time.perf_counter()-started,'results':rows,'model_records':model.records}
 path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def final_model(model,task,graph,sops,result,tag):
 prompt={'task':task,'graph':public_graph(graph,task),'sops':sops,'tool_observations':public_evidence(result),'output_schema':{'status':STATUSES,'reason':'简短且基于观测','evidence_tools':['actual tools used'],'localization':'UNKNOWN'}}
 messages=[{'role':'system','content':BASE+'\n根据提供的原始工具返回给最终判读，输出单个JSON对象。没有提前计算结论给你。'}, {'role':'user','content':json.dumps(prompt,ensure_ascii=False)}]
 return model.complete(messages,tag)

def react_run(model,task,graph,datasets,sops,tag,max_requests=7,checkpoint=None):
 # Shared business grounding is accounted for, then the model freely selects tools.
 # No proposed planner, semantic interpreter or SOP-ready set controls ReAct.
 tools=ReplayTools(graph,datasets);contexts=[];facts={}
 for original in tools.call('ground',None,task)['contexts']:
  ctx=copy.deepcopy(original);ctx['window']=task['window'];ctx['binding_id']=hashlib.sha256(stable({k:v for k,v in ctx.items() if k!='binding_id'}).encode()).hexdigest()[:12];contexts.append(ctx)
 messages=[{'role':'system','content':BASE+'\n你控制真实工具选择。每次输出JSON：调用工具用{"action":"tool","tool":工具名,"binding_id":候选中的ID或null}；结束用{"action":"finish","status":枚举,"reason":简短理由,"evidence_tools":[],"localization":"UNKNOWN"}。可直接使用公开图中的配置、会话和候选绑定，不要求按SOP前置步骤顺序调用，也不要求查完所有步骤才finish；只限合法scope、有效绑定、可用工具与预算。工具选择由你负责，解释器不会替你填最终status。'}, {'role':'user','content':json.dumps({'task':task,'graph':public_graph(graph,task),'sops':sops,'candidate_bindings':contexts,'status_enum':STATUSES},ensure_ascii=False)}]
 final=None;attempts=[];trace=[{'action':'ground','shared_setup':True}];started=time.perf_counter()
 for turn in range(max_requests):
  required={'rule':['rule'],'session':['session'],'ws':['session','channel'],'source':['channel'],'registry':['channel'],'client':['session'],'related_rules':['channel']}
  actions=[]
  for ctx in contexts:
   for tool in task['available_tools']:
    if tool=='ground' or any(not ctx.get(v) for v in required.get(tool,[])):continue
    actions.append({'step':{'id':tool,'tool':tool,'branches':[]},'context':ctx})
  candidates=[{'tool':'ground','binding_id':None}]+[{'tool':a['step']['tool'],'binding_id':a['context']['binding_id']} for a in actions]
  instruction={'available_actions':candidates,'remaining_requests_including_this':max_requests-turn,'remaining_tool_calls':task['tool_budget']-len(tools.calls),'note':'最后一次应finish；UNKNOWN也是合法答案，不能猜缺失证据。'}
  messages.append({'role':'user','content':json.dumps(instruction,ensure_ascii=False)})
  record=model.complete(messages,f'{tag}/turn-{turn+1}');attempts.append(record)
  if checkpoint:checkpoint()
  if record.get('error') or not isinstance(record.get('parsed'),dict):break
  answer=record['parsed'];messages.append({'role':'assistant','content':record['content']})
  if answer.get('action')=='finish':final=record;break
  match=next((a for a in actions if a['step']['tool']==answer.get('tool') and a['context']['binding_id']==answer.get('binding_id')),None)
  if answer.get('action')=='tool' and len(tools.calls)>=task['tool_budget']:
   payload={'error':'tool budget exhausted; no leaf call made'};trace.append({'action':'rejected','answer':answer})
  elif answer.get('action')=='tool' and answer.get('tool')=='ground':
   payload=tools.call('ground',None,task);contexts=[]
   for c in payload['contexts']:
    ctx=copy.deepcopy(c);ctx['window']=task['window'];ctx['binding_id']=hashlib.sha256(stable({k:v for k,v in ctx.items() if k!='binding_id'}).encode()).hexdigest()[:12];contexts.append(ctx)
   payload=copy.deepcopy(payload);payload['contexts']=contexts;trace.append({'action':'ground'})
  elif answer.get('action')=='tool' and match:
   step,ctx=match['step'],match['context'];payload=tools.call(step['tool'],ctx,task);facts.setdefault(ctx['binding_id'],{})[step['tool']]=payload;trace.append({'action':step['tool'],'binding':ctx['binding_id']})
  else:payload={'error':'invalid or not-ready action; no leaf call made'};trace.append({'action':'rejected','answer':answer})
  messages.append({'role':'user','content':json.dumps({'tool_result':payload},ensure_ascii=False)})
 if final is None:final={'parsed':None,'error':'no valid finish before model failure/budget exhaustion','usage':None}
 return {'method':'llm_react','status':final.get('parsed',{}).get('status','INVALID_MODEL_OUTPUT') if isinstance(final.get('parsed'),dict) else 'INVALID_MODEL_OUTPUT','llm_final':final,'contexts':contexts,'tool_trace':tools.calls,'trace':trace,'model_attempts':len(attempts),'leaf_calls':sum(not c['cache_hit'] for c in tools.calls),'leaf_cost':sum(c['leaf_cost'] for c in tools.calls),'cache_hits':sum(c['cache_hit'] for c in tools.calls),'elapsed_seconds':time.perf_counter()-started,'facts':facts}

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'results/llm_run.json');parser.add_argument('--final-only',action='store_true');parser.add_argument('--dry-run',action='store_true');a=parser.parse_args()
 graph,datasets,sops=environment();tasks={t['id']:t for t in load(ROOT/'fixtures/tasks.json')};started=time.perf_counter();rows=[]
 # Dry run writes prompts only and makes no network/model claims.
 if a.dry_run:
  task=tasks['M01']['public'];r=Planner(graph,ReplayTools(graph,datasets),sops,'graph_sop').run(task)
  data={'dry_run':True,'task':task,'graph':public_graph(graph,task),'sops':sops,'tool_observations':public_evidence(r)};a.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');print('dry-run prompt material written; no model called');return
 model=RealLLM(max_requests=60,max_tokens=900,timeout=60)
 for tid in FINAL_IDS:
  wrapper=tasks[tid];assert wrapper['llm_safe'];task=wrapper['public']
  for method in METHODS:
   result=Planner(graph,ReplayTools(graph,datasets),sops,method).run(task)
   result['llm_final']=final_model(model,task,graph,sops,result,f'{tid}/{method}/final')
   rows.append({'task_id':tid,'source_kind':wrapper['source_kind'],'result':result});save(a.output,rows,model,started)
   print(json.dumps({'task':tid,'method':method,'error':result['llm_final'].get('error'),'parsed':result['llm_final'].get('parsed'),'usage':result['llm_final'].get('usage')},ensure_ascii=False),flush=True)
 if not a.final_only:
  for tid in REACT_IDS:
   wrapper=tasks[tid];assert wrapper['llm_safe'];result=react_run(model,wrapper['public'],graph,datasets,sops,tid+'/react',checkpoint=lambda:save(a.output,rows,model,started))
   rows.append({'task_id':tid,'source_kind':wrapper['source_kind'],'result':result});save(a.output,rows,model,started)
   print(json.dumps({'task':tid,'method':'llm_react','status':result['status'],'requests':result['model_attempts'],'leaf_calls':result['leaf_calls']},ensure_ascii=False),flush=True)
 save(a.output,rows,model,started)
 print(json.dumps({'result_rows':len(rows),'actual_requests':len(model.records),'wall_seconds':time.perf_counter()-started},ensure_ascii=False))
if __name__=='__main__':main()
