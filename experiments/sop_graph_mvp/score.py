"""Only scorer reads gold. Explicit UNKNOWN correctness is reported separately."""
import argparse,json
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--input',type=Path,default=ROOT/'results/deterministic.json');p.add_argument('--output',type=Path,default=ROOT/'results/score.json');a=p.parse_args()
gold={x['id']:x for x in json.loads((ROOT/'fixtures/gold.json').read_text())};rows=json.loads(a.input.read_text())['results'];summary={};details=[]
for row in rows:
 result=row['result'];tid=row['task_id'];method=result['method'];g=gold[tid];parsed=result.get('llm_final',{}).get('parsed')
 status=(parsed.get('status','INVALID_MODEL_OUTPUT') if isinstance(parsed,dict) else 'INVALID_MODEL_OUTPUT') if 'llm_final' in result else result['status']
 if not isinstance(status,str):status='INVALID_MODEL_OUTPUT'
 calls={c['tool'] for c in result['tool_trace']};coverage=set(g['sufficient_tools'])<=calls
 s=summary.setdefault(method,dict(tasks=0,correct=0,unknown_expected=0,unknown_correct=0,reference_check_coverage=0,leaf_calls=0,relative_leaf_cost=0))
 s['tasks']+=1;s['correct']+=status==g['expected'];s['unknown_expected']+=g['expected']=='UNKNOWN';s['unknown_correct']+=(status==g['expected']=='UNKNOWN');s['reference_check_coverage']+=coverage;s['leaf_calls']+=result['leaf_calls'];s['relative_leaf_cost']+=result['leaf_cost']
 details.append({'task_id':tid,'method':method,'expected':g['expected'],'status':status,'correct':status==g['expected'],'reference_check_coverage':coverage})
out={'scope':'development examples and correlated historical replay; no held-out generalization claim','summary':summary,'details':details};a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False))
