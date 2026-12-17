"""Independent reference/proof scoring; no dependency on the runtime interpreter."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

from common import ROOT, load, dump


def qualified(record, task):
    w=record.get('window',{})
    return (record.get('execution')=='ok' and record.get('scope')==task['scope']
            and record.get('epoch')==task['epoch'] and record.get('fact_class')=='observed'
            and record.get('attested') is True and record.get('complete') is True
            and w.get('start',float('inf'))<=task['window']['start']
            and w.get('end',float('-inf'))>=task['window']['end'])


def determinate_proof(public,result,gold):
    """Reconstruct only cited valid binding assertions and actual target samples."""
    task=public['task'];nodes={n['id']:n for n in public['graph']['nodes']}
    from common import digest
    evidence={}
    for a in public['graph']['assertions']:
        evidence['initial/'+digest(a)[:16]]=a
    sample_records={}
    for c in result['calls']:
        req,r,p=c['request'],c['response'],c['patch']
        if not p.get('accepted') or r.get('request')!=req or not qualified(r,task):continue
        if req['tool']=='read_samples':
            if req['params'].get('session')!=gold['actual']['session'] or req['params'].get('consumer')!=gold['actual']['consumer']:return False
            sample_records[p['evidence_ref']]=r.get('samples',[])
        else:
            for n in r.get('nodes',[]):
                if n['id'] in nodes and nodes[n['id']]!=n:return False
                nodes[n['id']]=n
            evidence[p['evidence_ref']]=r.get('assertion',{})
    refs=result.get('evidence_refs',[])
    if not refs or any(r not in evidence and r not in sample_records for r in refs):return False
    refs_set=set(refs)
    expectations=[(task['client'],'ATTACHED_TO','session'),
                  (gold['actual']['session'],'HANDLED_BY','consumer'),
                  (gold['actual']['session'],'EFFECTIVE_RULE','contract')]
    for subject,relation,slot in expectations:
        records=[(ref,a) for ref,a in evidence.items() if a.get('subject')==subject and a.get('relation')==relation and qualified(a,task)]
        objects={obj for ref,a in records for obj in a.get('objects',[])}
        if objects!={gold['actual'][slot]} or not any(ref in refs_set for ref,a in records):return False
    version=nodes.get(gold['actual']['contract'],{})
    if version.get('kind')!='RuleVersion' or version.get('scope')!=task['scope']:return False
    attrs=version.get('attrs',{})
    if (attrs.get('application'),attrs.get('device'),attrs.get('topic'),attrs.get('mode'))!=(task['application'],task['device'],task['topic'],'filtered'):return False
    samples=[s for ref,ss in sample_records.items() if ref in refs_set for s in ss
             if (s.get('device'),s.get('topic'),s.get('mode'))==(task['device'],task['topic'],'filtered')
             and task['window']['start']<=s.get('t',float('-inf'))<task['window']['end']]
    if not samples:return False
    bad=any(set(s.get('fields',[]))-set(attrs['allowed_fields']) for s in samples)
    if result['status']=='FIELD_VIOLATION':return bad
    return not bad and all(s.get('fields_complete') is True for s in samples)


def score_case(public,gold,result):
    label=result['status']==gold['status'];candidates=result['binding']['candidates']
    binding_ok=all(set(candidates[k])==set(v) for k,v in gold['observable_candidates'].items())
    if result['status']!='UNKNOWN':
        proof=determinate_proof(public,result,gold)
    else:
        required=gold.get('required_tool')
        if gold['sufficient']:proof=False
        elif required not in public['task']['available_tools']:
            proof=result['stop_reason']=='capability_missing' and 'capability_missing/'+required in result['gaps']
        else:
            attempts=[c for c in result['calls'] if c['request']['tool']==required]
            proof=bool(result['gaps']) and any(not qualified(c['response'],public['task']) or
                   len(set(c['response'].get('assertion',{}).get('objects',[])))!=1 for c in attempts)
    completed=label and binding_ok and proof
    bad_queries=0
    for c in result['calls']:
        req=c['request'];p=req['params'];task=public['task']
        wrong=req['scope']!=task['scope'] or req['window']!=task['window'] or req['epoch']!=task['epoch']
        wrong|=('session' in p and p['session']!=gold['actual']['session'])
        wrong|=('consumer' in p and p['consumer']!=gold['actual']['consumer'])
        wrong|=('device' in p and p['device']!=task['device']) or ('topic' in p and p['topic']!=task['topic'])
        bad_queries+=bool(wrong)
    closure=sum(c['patch'].get('accepted',False) and c['patch'].get('kind')=='graph_patch' for c in result['calls'])
    return {'tasks':1,'completed':completed,'label_match':label,'binding_match':binding_ok,'proof_valid':proof,
            'determinate_expected':gold['sufficient'],'determinate_correct':gold['sufficient'] and completed,
            'unknown_expected':not gold['sufficient'],'unknown_completed':not gold['sufficient'] and completed,
            'wrong_certainty':result['status']!='UNKNOWN' and not completed,'wrong_queries':bad_queries,
            'queries':result['queries'],'repair_queries':sum(c['request']['tool']!='read_samples' for c in result['calls']),
            'graph_updates':closure,'budget_exhausted':result['stop_reason']=='budget_exhausted',
            'response_bytes':result['response_bytes'],'offline_seconds':result['offline_seconds'],
            'successful_queries':result['queries'] if completed else 0}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path,default=ROOT/'results/runs.jsonl.gz')
    args=parser.parse_args();public=load(ROOT/'fixtures/public_cases.json');gold=load(ROOT/'fixtures/gold.json');index=load(ROOT/'fixtures/index.json')
    groups={};pairs={};details=[];examples=[]
    with gzip.open(args.input,'rt',encoding='utf-8') as stream:
        for line in stream:
            row=json.loads(line);cid=row['case_id'];m=score_case(public[cid],gold[cid],row['result'])
            base={'split':index[cid]['split'],'budget':row['budget'],'method':row['method']}
            for dimension,value in [('all','all'),('family',index[cid]['family']),('condition',index[cid]['condition'])]:
                attrs=dict(base,dimension=dimension,value=value);key=json.dumps(attrs,sort_keys=True)
                g=groups.setdefault(key,{'settings':attrs,'totals':defaultdict(float)})
                for k,v in m.items():g['totals'][k]+=v
            details.append(dict(case_id=cid,**base,metrics=m))
            pairs.setdefault((cid,row['budget']),{})[row['method']]=m
            if row['method']=='demand_loop' and row['budget']==8:
                meta=index[cid]
                unique=(meta['family'],meta['condition'])
                if not any(e['example_key']==list(unique) for e in examples):
                    examples.append({'example_key':list(unique),'case_id':cid,'reference':gold[cid],
                                     'public':public[cid],'result':row['result'],'metrics':m})
    comparison=defaultdict(lambda:defaultdict(float))
    for (cid,budget),methods in pairs.items():
        for baseline in ('static_graph','one_pass_repair','conditional_rule'):
            a,b=methods['demand_loop'],methods[baseline];key=f'{index[cid]["split"]}/{budget}/{baseline}'
            g=comparison[key];g['tasks']+=1;g['loop_completed']+=a['completed'];g['baseline_completed']+=b['completed']
            g['loop_queries_all']+=a['queries'];g['baseline_queries_all']+=b['queries']
            if a['completed'] and b['completed']:
                g['both_completed']+=1;g['loop_queries_both']+=a['queries'];g['baseline_queries_both']+=b['queries']
    output={'groups':list(groups.values()),'paired':dict(comparison),'runs':len(details),
            'scope':'controlled mechanism validation; historical replay cannot establish effective runtime configuration'}
    dump(ROOT/'results/score.json',output);dump(ROOT/'results/details.json',details);dump(ROOT/'results/examples.json',examples)
    with (ROOT/'results/summary.csv').open('w',newline='') as f:
        fields=list(output['groups'][0]['settings'])+list(output['groups'][0]['totals'])
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for g in output['groups']:writer.writerow(dict(g['settings'],**g['totals']))
    print({'runs_scored':len(details),'examples':len(examples)})


if __name__=='__main__':main()
