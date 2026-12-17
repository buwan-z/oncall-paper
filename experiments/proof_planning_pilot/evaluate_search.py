"""Run selected methods with common, frozen E2 evidence and independent scoring."""
from __future__ import annotations

import argparse
import gzip
import json
import time
from collections import defaultdict
from pathlib import Path

from adapter import ROOT, BASE, execute
from common import load, dump, file_sha, digest
from freeze import verify as verify_e2
from policies import static_policy, conditional_rule, proof_policy
from model import World, Rollout
from search import data
from score import score_row


def verify_selection(selection):
    for row in selection['files']:
        assert file_sha(ROOT/row['path'])==row['sha256'], row['path']
    assert file_sha(BASE/'FREEZE.json')==selection['base_freeze_sha256']
    verify_e2()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--search', type=Path,default=ROOT/'results/search_final.json')
    args=parser.parse_args()
    output=ROOT/'results/evaluation.jsonl.gz'
    if output.exists():raise SystemExit('Evaluation exists; preserve it and use a new version.')
    selection=load(ROOT/'SELECTION.json');verify_selection(selection)
    search=load(args.search)
    assert file_sha(args.search)==selection['search_sha256']
    cases,index,all_sops=data();gold=load(BASE/'fixtures/gold.json')
    reps=[(cid,p) for cid,p in cases.items() if index[cid]['split']=='development' and index[cid]['candidates']==1]
    evaluation=[(cid,p) for cid,p in cases.items() if index[cid]['split']=='evaluation']
    pool={tuple(row['order']) for row in search['baseline_search']}
    preparation,models={},{}
    started=time.perf_counter()
    # Baselines additionally get per-library training-only order selection.
    for library in (8,16,24):
        worlds=[World(p,all_sops[:library]) for cid,p in reps]
        models[library]=worlds
        settings={}
        for branch in (False,True):
            scores=[(sum(w.follow(0,order,branch) for w in worlds),order) for order in pool]
            cost,order=min(scores)
            settings['conditional' if branch else 'static']={'order':order,'development_queries':cost}
        preparation[library]=settings
    # Every tuning result below is written before the first evaluation run.
    fold_preparation={}
    initial_pool=[tuple(x) for x in search['initial_order_pool']]
    for family in sorted({x['family'] for x in index.values()}):
        filtered=[w for (cid,p),w in zip(reps,models[16]) if index[cid]['family']!=family]
        cost,order=min((sum(w.follow(0,o,True) for w in filtered),o) for o in initial_pool)
        fold_preparation[family]={'order':order,'training_queries':cost,
            'training_case_ids':[cid for cid,p in reps if index[cid]['family']!=family]}
    input_lock={'search_sha256':file_sha(args.search),'per_library':preparation,'prior_stress':fold_preparation,
                'proof':search['selection']['proof'],'rollout_depth':search['selection']['rollout_depth'],
                'files':[{'path':p.name,'sha256':file_sha(p)} for p in sorted(ROOT.glob('*.py'))],
                'base_freeze_sha256':file_sha(BASE/'FREEZE.json'),
                'preparation_seconds':time.perf_counter()-started,
                'scope':'public E2 reused after exposure; not a new blind test'}
    dump(ROOT/'EVALUATION_FREEZE.json',input_lock)
    groups={};examples=[];pairs={};run_count=0;fallbacks={}
    def save_result(row,stream):
        nonlocal run_count
        cid=row['case_id'];values,details=score_row(row,cases[cid],gold[cid])
        row['metrics'],row['target_scores']=values,details
        stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
        pairkey=(row['study'],cid,row['library'],row['budget'])
        pairs.setdefault(pairkey,{})[row['method']]=values
        for dim,value in [('all','all'),('family',index[cid]['family']),('targets',index[cid]['targets'])]:
            attrs={k:row[k] for k in ('study','library','budget','method')};attrs.update(dimension=dim,value=value)
            key=json.dumps(attrs,sort_keys=True)
            g=groups.setdefault(key,{'settings':attrs,'totals':defaultdict(float)})
            for k,v in values.items():g['totals'][k]+=v
        if not values['tasks_correct'] and len(examples)<32:
            examples.append({k:row[k] for k in ('case_id','study','library','budget','method','target_scores')})
        run_count+=1

    with gzip.open(output,'wt',encoding='utf-8') as stream:
        for library in (8,16,24):
            settings=preparation[library]
            rollout=Rollout(models[library],settings['conditional']['order'],True,depth=input_lock['rollout_depth'])
            policy_factories={
                'original_rule':None, 'original_adaptive':None,
                'tuned_static':static_policy(settings['static']['order']),
                'tuned_conditional':conditional_rule(settings['conditional']['order']),
                'proof_progress':proof_policy(input_lock['proof']['power'],input_lock['proof']['bonus']),
                'cost_rollout':rollout}
            for case_number,(cid,public) in enumerate(evaluation):
                for budget in (8,24,64):
                    methods=list(policy_factories)
                    offset=case_number%len(methods);methods=methods[offset:]+methods[:offset]
                    for name in methods:
                        method='adaptive' if name=='original_adaptive' else 'rule_graph'
                        result=execute(public,all_sops[:library],method,budget,selector=policy_factories[name])
                        save_result({'case_id':cid,'study':'main','library':library,'budget':budget,'method':name,
                            'public_input_digest':digest(public),'result':result},stream)
                if (case_number+1)%48==0:
                    print({'library':library,'cases':case_number+1,'runs':run_count,
                           'elapsed':round(time.perf_counter()-started,2)},flush=True)
            fallbacks[str(library)]={'calls':rollout.calls,'fallbacks':rollout.fallbacks,
                'value_nodes':len(rollout.value_cache),'cap_hits':rollout.cap_hits}

        # Prior-transfer stress: remove every development world of the evaluated
        # mechanism. The support checker still knows its public domain semantics.
        for family in sorted({x['family'] for x in index.values()}):
            filtered=[w for (cid,p),w in zip(reps,models[16]) if index[cid]['family']!=family]
            order=fold_preparation[family]['order']
            rollout=Rollout(filtered,order,True,depth=2)
            for cid,public in evaluation:
                if index[cid]['family']!=family:continue
                for budget in (8,64):
                    for name,selector in [('tuned_conditional',conditional_rule(order)),('cost_rollout',rollout)]:
                        result=execute(public,all_sops[:16],'rule_graph',budget,selector=selector)
                        save_result({'case_id':cid,'study':'leave_family_out_prior','library':16,'budget':budget,
                            'method':name,'public_input_digest':digest(public),'result':result},stream)
            fallbacks['leave_out/'+family]={'calls':rollout.calls,'fallbacks':rollout.fallbacks,'training_worlds':len(filtered)}
    comparisons={}
    for baseline in ('original_rule','tuned_static','tuned_conditional'):
        for study in ('main','leave_family_out_prior'):
            for library in ((8,16,24) if study=='main' else (16,)):
                for budget in ((8,24,64) if study=='main' else (8,64)):
                    selected=[v for (st,cid,l,b),v in pairs.items() if (st,l,b)==(study,library,budget)
                              and baseline in v and 'cost_rollout' in v]
                    if not selected:continue
                    g=defaultdict(float)
                    for p in selected:
                        base,candidate=p[baseline],p['cost_rollout']
                        g['tasks']+=1;g['baseline_correct']+=base['tasks_correct'];g['candidate_correct']+=candidate['tasks_correct']
                        g['baseline_queries_all']+=base['queries'];g['candidate_queries_all']+=candidate['queries']
                        if base['tasks_correct'] and candidate['tasks_correct']:
                            g['both_successful']+=1;g['baseline_queries_both']+=base['queries'];g['candidate_queries_both']+=candidate['queries']
                            g['candidate_wins']+=candidate['queries']<base['queries'];g['candidate_losses']+=candidate['queries']>base['queries']
                    comparisons[f'{study}/{library}/{budget}/{baseline}']=dict(g)
    dump(ROOT/'results/score.json',{'runs':run_count,'groups':list(groups.values()),'paired':comparisons,
         'fallbacks':fallbacks,'elapsed_seconds':time.perf_counter()-started,'network_calls':0,
         'scope':'exploratory reuse of known synthetic data, with training-only parameter choice and prior-family stress'})
    dump(ROOT/'results/failures.json',examples)
    print({'runs':run_count,'elapsed_seconds':time.perf_counter()-started,'output':str(output)},flush=True)


if __name__=='__main__':main()
