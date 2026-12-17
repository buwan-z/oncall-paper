"""Run the two offline experiments. Never reads gold or calls external services."""
import argparse
import json
import time
from pathlib import Path

from contract_engine import contract_check, handwritten_check
from selection import candidates, choose

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'results/runs.json');args=parser.parse_args()
    claim_cases=json.loads((ROOT/'fixtures/claims_public.json').read_text())
    selection_cases=json.loads((ROOT/'fixtures/selection_public.json').read_text())
    started=time.perf_counter();a_rows=[];b_rows=[]
    for ident,case in claim_cases.items():
        for method in ['typed_only_ablation','handwritten_full_rules','declarative_contract']:
            t0=time.perf_counter()
            if method=='handwritten_full_rules':
                status,reason=handwritten_check(case['claim'],case['evidence']);result={'status':status,'reason':reason}
            else:result=contract_check(case['claim'],case['evidence'],relaxed=method=='typed_only_ablation')
            a_rows.append({'case_id':ident,'method':method,'result':result,'seconds':time.perf_counter()-t0})
    for ident,task in selection_cases.items():
        pool,preprocess=candidates(task['raw_evidence'])
        for method in ['full_raw','generic_projection','per_claim_rule','rule_union_prune','joint_contract_selection']:
            t0=time.perf_counter();result=choose(task,method,pool)
            b_rows.append({'case_id':ident,'method':method,'result':result,'selection_seconds':time.perf_counter()-t0,
                           'preprocessing':preprocess,'candidate_count':len(pool)})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({'A':a_rows,'B':b_rows,'wall_seconds':time.perf_counter()-started,
                                      'network_calls':0,'model_calls':0,'note':'local typed claims and payload selection; bytes are not tokens'},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'A_rows':len(a_rows),'B_rows':len(b_rows),'wall_seconds':time.perf_counter()-started,'external_calls':0}))


if __name__=='__main__':main()
