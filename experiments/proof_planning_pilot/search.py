"""Development-only finite search; evaluation is a separate frozen invocation."""
from __future__ import annotations

import argparse
import random
import time

from adapter import ROOT, BASE, execute
from common import load, dump, PRIORITY, file_sha, digest
from policies import static_policy, conditional_rule, proof_policy
from model import World, Rollout
from score import score_row


def data():
    cases = load(BASE/'fixtures/public_cases.json')
    index = load(BASE/'fixtures/index.json')
    sops = sorted((load(p) for p in (BASE/'sops').glob('*.json')), key=lambda s:s['order'])
    return cases, index, sops


def order_pool():
    core = ['session', 'rule', 'registry', 'ws', 'source_summary', 'source', 'client', 'stream']
    pool = {tuple(core + ['discovery', 'field_policy'])}
    rng = random.Random(20261202)
    while len(pool) < 65:
        values = list(core)
        rng.shuffle(values)
        pool.add(tuple(values + ['discovery', 'field_policy']))
    for prefix in [('session','rule','source','ws','registry','client','stream','source_summary'),
                   ('client','session','rule','source','ws','registry','stream','source_summary'),
                   ('session','client','rule','source','ws','registry','stream','source_summary'),
                   ('source','session','rule','client','registry','ws','stream','source_summary')]:
        pool.add(prefix + ('discovery','field_policy'))
    return sorted(pool)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=str(ROOT/'results/search.json'))
    args = parser.parse_args()
    from pathlib import Path
    if Path(args.output).exists():
        raise SystemExit('Search output exists; use a new output path to preserve it.')
    cases, index, all_sops = data()
    gold = load(BASE/'fixtures/gold.json')
    representatives = [(cid,p) for cid,p in cases.items() if index[cid]['split']=='development' and index[cid]['candidates']==1]
    sops = all_sops[:16]
    worlds = [World(p,sops) for cid,p in representatives]
    started = time.perf_counter()
    rows, seen = [], set()
    def assess(order):
        if order in seen:
            return
        seen.add(order)
        for branch in (False, True):
            costs = [w.follow(0,order,branch) for w in worlds]
            rows.append({'order':order,'branch':branch,'queries':sum(costs),'case_queries':dict(zip((cid for cid,p in representatives),costs))})
    pool = order_pool()
    for i,order in enumerate(pool):
        assess(order)
        if (i+1)%16==0:
            print({'orders':i+1,'elapsed_seconds':round(time.perf_counter()-started,2)},flush=True)
    # Additional adjacent-swap improvement is development-only and fully logged.
    for branch in (False,True):
        for iteration in range(3):
            best = min((r for r in rows if r['branch']==branch),key=lambda r:(r['queries'],r['order']))
            old_cost = best['queries']
            for j in range(7):
                order = list(best['order']);order[j],order[j+1] = order[j+1],order[j]
                assess(tuple(order))
            if min(r['queries'] for r in rows if r['branch']==branch) >= old_cost:
                break
    best_fixed = min((r for r in rows if not r['branch']),key=lambda r:(r['queries'],r['order']))
    best_branch = min((r for r in rows if r['branch']),key=lambda r:(r['queries'],r['order']))
    # Check simulator against the real frozen executor, with independent proof scoring.
    selected_results = []
    def real_assess(name, selector):
        totals = {'tasks':0,'correct':0,'queries':0,'relative_cost':0,'wrong_certainty':0}
        for cid,p in representatives:
            result = execute(p,sops,'rule_graph',64,selector=selector)
            values,details = score_row({'result':result},p,gold[cid])
            totals['tasks'] += 1;totals['correct'] += values['tasks_correct'];totals['queries'] += result['queries']
            totals['relative_cost'] += result['relative_cost'];totals['wrong_certainty'] += values['wrong_certainty']
        selected_results.append(dict(name=name,**totals))
        print(selected_results[-1],flush=True)
        return totals
    fixed = real_assess('selected_static',static_policy(best_fixed['order']))
    branch = real_assess('selected_conditional',conditional_rule(best_branch['order']))
    assert fixed['queries']==best_fixed['queries'] and branch['queries']==best_branch['queries']
    proof_rows=[]
    for power in (1,2,3):
        for bonus in (0,1,3):
            name=f'proof_p{power}_b{bonus}'
            result=real_assess(name,proof_policy(power,bonus))
            proof_rows.append(dict(power=power,bonus=bonus,**result))
    rollout_rows=[]
    for depth in (1,2):
        selector = Rollout(worlds,best_branch['order'],True,depth=depth)
        result = real_assess(f'rollout_depth_{depth}',selector)
        rollout_rows.append(dict(depth=depth,fallbacks=selector.fallbacks,calls=selector.calls,
             value_nodes=len(selector.value_cache),cap_hits=selector.cap_hits,**result))
    best_proof = min(proof_rows,key=lambda r:(-r['correct'],r['queries'],r['power'],r['bonus']))
    best_rollout = min(rollout_rows,key=lambda r:(-r['correct'],r['queries'],r['depth']))
    selection={'fixed_order':best_fixed['order'],'conditional_order':best_branch['order'],
               'proof':{'power':best_proof['power'],'bonus':best_proof['bonus']},'rollout_depth':best_rollout['depth']}
    output={'scope':'post-hoc method development on public E2; no new blind evaluation',
        'training_case_ids':[cid for cid,p in representatives],'training_split':'development',
        'representatives':len(representatives),'baseline_orders_searched':len(seen),'initial_order_pool':pool,
        'baseline_search':rows,'selected_real_results':selected_results,'rollout_results':rollout_rows,
        'selection':selection,'training_model_states':sum(len(w.states) for w in worlds),
        'elapsed_seconds':time.perf_counter()-started,'base_freeze_sha256':file_sha(BASE/'FREEZE.json'),
        'public_fixture_sha256':file_sha(BASE/'fixtures/public_cases.json'),
        'prepared_training_records':sum(len(w.responses) for w in worlds),
        'no_evaluation_results_used_in_selection':True,'network_calls':0}
    dump(args.output,output)
    lock={'selection':selection,'search_sha256':file_sha(args.output),
          'files':[{'path':p.name,'sha256':file_sha(p)} for p in sorted(ROOT.glob('*.py'))],
          'base_freeze_sha256':file_sha(BASE/'FREEZE.json')}
    dump(ROOT/'SELECTION.json',lock)
    print({'selected':selection,'elapsed_seconds':output['elapsed_seconds']},flush=True)


if __name__=='__main__':
    main()
