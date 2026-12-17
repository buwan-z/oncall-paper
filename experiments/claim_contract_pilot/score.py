"""Independent labels describe raw source facts and the specified observation interventions."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path,default=ROOT/'results/runs.json');parser.add_argument('--output',type=Path,default=ROOT/'results/score.json');args=parser.parse_args()
    run=json.loads(args.input.read_text());gold_a=json.loads((ROOT/'fixtures/claims_gold.json').read_text());gold_b=json.loads((ROOT/'fixtures/selection_gold.json').read_text())
    sa=defaultdict(lambda:defaultdict(int));sb=defaultdict(lambda:defaultdict(float));details=[]
    for row in run['A']:
        ref=gold_a[row['case_id']];r=row['result'];s=sa[row['method']]
        matched=r['status']==ref['status'] and r['reason']==ref['reason']
        for key,value in {'cases':1,'matched':matched,'expected_unknown':ref['status']=='UNKNOWN',
                          'unknown_correct':ref['status']=='UNKNOWN' and matched,
                          'unsupported_certainty':ref['status']=='UNKNOWN' and r['status']!='UNKNOWN',
                          'expected_determinate':ref['status']!='UNKNOWN',
                          'determinate_correct':ref['status']!='UNKNOWN' and matched,
                          'unnecessary_unknown':ref['status']!='UNKNOWN' and r['status']=='UNKNOWN'}.items():s[key]+=value
        details.append(dict(experiment='A',case_id=row['case_id'],method=row['method'],matched=matched,expected=ref,actual=r))
    for row in run['B']:
        ref=[(g['status'],g['reason']) for g in gold_b[row['case_id']]];actual=[tuple(x) for x in row['result']['states']]
        matched=actual==ref;s=sb[row['method']]
        determinate=any(r[0]!='UNKNOWN' for r in ref)
        for key,value in {'tasks':1,'all_claims_preserved':matched,'claims':len(ref),
                          'claims_matched':sum(a==b for a,b in zip(actual,ref)),
                          'tasks_with_determinate_claims':determinate,'determinate_tasks_preserved':determinate and matched,
                          'serialized_bytes':row['result']['serialized_bytes'],
                          'selection_seconds':row['selection_seconds'],'candidate_checks':row['result']['candidate_checks']}.items():s[key]+=value
        details.append(dict(experiment='B',case_id=row['case_id'],method=row['method'],matched=matched,expected=ref,actual=actual,serialized_bytes=row['result']['serialized_bytes']))
    a_map=defaultdict(dict);b_map=defaultdict(dict)
    for r in run['A']:a_map[r['case_id']][r['method']]=(r['result']['status'],r['result']['reason'])
    for r in run['B']:b_map[r['case_id']][r['method']]=r
    differences_a=[key for key,r in a_map.items() if r['handwritten_full_rules']!=r['declarative_contract']]
    byte_differences=[{'task':key,'rule_bytes':r['per_claim_rule']['result']['serialized_bytes'],'joint_bytes':r['joint_contract_selection']['result']['serialized_bytes']}
                      for key,r in b_map.items() if r['per_claim_rule']['result']['serialized_bytes']!=r['joint_contract_selection']['result']['serialized_bytes']]
    pruned_differences=[{'task':key,'pruned_bytes':r['rule_union_prune']['result']['serialized_bytes'],'joint_bytes':r['joint_contract_selection']['result']['serialized_bytes']}
                        for key,r in b_map.items() if 'rule_union_prune' in r and r['rule_union_prune']['result']['serialized_bytes']!=r['joint_contract_selection']['result']['serialized_bytes']]
    output={'A_summary':dict(sa),'B_summary':dict(sb),'A_strong_rule_disagreements':differences_a,
            'B_rule_vs_joint_byte_differences':byte_differences,'B_pruned_rule_vs_joint_byte_differences':pruned_differences,'details':details,
            'limitations':'Development fixtures with structured claims; no live incidents, no LLM effect, no token or money savings measured.'}
    args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in output.items() if k!='details'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
