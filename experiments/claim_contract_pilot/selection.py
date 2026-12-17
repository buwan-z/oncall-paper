"""Finite evidence representation selection. All input evidence is already acquired."""
import copy
import hashlib
import itertools
import json
import time

from contract_engine import contract_check, handwritten_check


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()


def payload_bytes(claims,evidence):
    return len(encoded({'claims':claims,'evidence':evidence}))


def project(e):
    out=copy.deepcopy(e)
    if e['kind'].endswith('_timeline') and len(e['data']['times'])>6:
        out['id']=e['id']+'-projection'
        out['data']['times']=e['data']['times'][:3]+e['data']['times'][-3:]
        out['coverage']={'mode':'partial','attested':False,'basis':'first/last three; absence and max-gap coverage not preserved'}
    return out


def candidates(raw):
    started=time.perf_counter();out=copy.deepcopy(raw);scanned=0
    for e in raw:
        if not e['kind'].endswith('_timeline'):continue
        scanned+=len(e['data']['times'])
        sampled=project(e)
        if sampled['data']!=e['data']:out.append(sampled)
        if e['coverage'].get('mode')=='complete' and e['coverage'].get('attested') is True:
            times=sorted(t for t in e['data']['times'] if e['window']['start']<=t<e['window']['end'])
            compact=copy.deepcopy(e);compact['id']=e['id']+'-stats'
            compact['kind']=e['kind'].replace('_timeline','_stats')
            compact['data']={'count':len(times),'max_adjacent_gap':max((b-a for a,b in zip(times,times[1:])),default=None)}
            compact['lineage']={'source_digest':hashlib.sha256(encoded(e)).hexdigest(),'operation':'count and max adjacent difference in declared window','scanned_events':len(e['data']['times'])}
            out.append(compact)
    return out,{'raw_events_scanned':scanned,'preprocessing_seconds':time.perf_counter()-started,
                'raw_input_bytes_read':len(encoded(raw))}


def states(claims,evidence,handwritten=False):
    if handwritten:return [handwritten_check(c,evidence) for c in claims]
    return [(r['status'],r['reason']) for r in (contract_check(c,evidence) for c in claims)]


def minimum_subset(claims,pool,target,handwritten=False):
    best=None;checks=0
    for n in range(1,len(pool)+1):
        for indices in itertools.combinations(range(len(pool)),n):
            trial=[pool[i] for i in indices];cost=payload_bytes(claims,trial)
            if best is not None and cost>=best[0]:continue
            checks+=1
            if states(claims,trial,handwritten)==target:best=(cost,trial)
    if best is None:raise ValueError('No evidence-preserving subset; raw inputs should always remain candidates')
    return best[1],checks


def choose(task,method,pool):
    claims,raw=task['claims'],task['raw_evidence'];checks=0
    if method=='full_raw':chosen=raw
    elif method=='generic_projection':chosen=[project(e) for e in raw]
    elif method in ('per_claim_rule','rule_union_prune'):
        union={}
        for claim in claims:
            target=states([claim],raw,handwritten=True)
            subset,n=minimum_subset([claim],pool,target,handwritten=True);checks+=n
            union.update({e['id']:e for e in subset})
        chosen=list(union.values())
        if method=='rule_union_prune':
            target=states(claims,raw,handwritten=True)
            changed=True
            while changed:
                changed=False
                for candidate in sorted(chosen,key=lambda e:len(encoded(e)),reverse=True):
                    trial=[e for e in chosen if e['id']!=candidate['id']]
                    if not trial:continue
                    checks+=1
                    if states(claims,trial,handwritten=True)==target:
                        chosen=trial;changed=True;break
    elif method=='joint_contract_selection':
        chosen,checks=minimum_subset(claims,pool,states(claims,raw))
    else:raise ValueError(method)
    return {'selected_evidence':chosen,'serialized_bytes':payload_bytes(claims,chosen),
            'states':states(claims,chosen),'candidate_checks':checks}
