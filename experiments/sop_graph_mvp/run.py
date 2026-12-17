from __future__ import annotations
import argparse,json,time
from pathlib import Path
from engine import ROOT,environment,load,Planner,ReplayTools
METHODS=['full_sop','parameterized_rule_sop','graph_sop']
def run():
 parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'results/deterministic.json');args=parser.parse_args()
 graph,datasets,sops=environment();rows=[];start=time.perf_counter()
 for wrapper in load(ROOT/'fixtures/tasks.json'):
  for method in METHODS:
   result=Planner(graph,ReplayTools(graph,datasets),sops,method).run(wrapper['public'])
   rows.append({'task_id':wrapper['id'],'source_kind':wrapper['source_kind'],'result':result})
 output={'experiment':'offline source-separated tool replay, not new live cluster experiment','independent_incident_count':None,'note':'9 development tasks; related capture slices and one repeated mechanism are not independent incidents','wall_seconds':time.perf_counter()-start,'results':rows}
 args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'rows':len(rows),'wall_seconds':output['wall_seconds'],'methods':{m:{'statuses':[r['result']['status'] for r in rows if r['result']['method']==m],'leaf_calls':sum(r['result']['leaf_calls'] for r in rows if r['result']['method']==m),'leaf_cost':sum(r['result']['leaf_cost'] for r in rows if r['result']['method']==m)} for m in METHODS}},ensure_ascii=False))
if __name__=='__main__':run()
