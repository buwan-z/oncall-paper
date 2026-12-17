"""Check exact matrix, source preservation, response provenance and recomputed scoring."""
import gzip
import json

from common import ROOT, REPO, METHODS, BUDGETS, load, dump, file_sha, digest, request_key
from freeze import verify
from score import score_case


def main():
    lock=verify();original=load(ROOT/'ORIGINAL_MANIFEST.json')
    for row in original:assert file_sha(REPO/row['path'])==row['sha256'],row['path']
    public,backend,gold,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','gold','index')]
    details={(r['case_id'],r['budget'],r['method']):r['metrics'] for r in load(ROOT/'results/details.json')}
    expected={(cid,b,m) for cid in public for b in BUDGETS for m in METHODS}
    seen=set();query_count=0;wrong_certainty=0;method_results={}
    for meta in index.values():
        for row in meta.get('provenance',{}).get('source_files',[]):
            assert file_sha(REPO/row['path'])==row['sha256']
    with gzip.open(ROOT/'results/runs.jsonl.gz','rt',encoding='utf-8') as stream:
        for line in stream:
            row=json.loads(line);cid=row['case_id'];r=row['result'];key=(cid,row['budget'],row['method'])
            assert key not in seen;seen.add(key)
            assert row['public_digest']==digest(public[cid])
            assert row['split']==index[cid]['split']
            assert len(r['calls'])==r['queries']<=row['budget']
            assert len({request_key(c['request']) for c in r['calls']})==r['queries']
            assert sum(e['event']=='rebind' for e in r['trace'])==r['queries']
            assert r['graph_updates']==sum(c['patch'].get('kind')=='graph_patch' and c['patch'].get('accepted') for c in r['calls'])
            for c in r['calls']:
                req=c['request'];assert req['tool'] in public[cid]['task']['available_tools']
                entry=backend[cid].get(request_key(req));assert entry is not None
                assert entry['request']==req and entry['response']==c['response']
                if c['patch']['accepted']:
                    assert c['response']['scope']==public[cid]['task']['scope']
                    assert c['response']['epoch']==public[cid]['task']['epoch']
                query_count+=1
            recalculated=score_case(public[cid],gold[cid],r)
            assert recalculated==details[key]
            wrong_certainty+=recalculated['wrong_certainty']
            if row['method'] in ('conditional_rule','demand_loop'):
                method_results[key]=(r['status'],r['binding'],r['queries'],[c['request'] for c in r['calls']])
    assert seen==expected,(len(expected-seen),len(seen-expected))
    for (cid,budget,method),value in method_results.items():
        if method=='conditional_rule':assert value==method_results[(cid,budget,'demand_loop')]
    output={'runs_audited':len(seen),'responses_audited':query_count,'frozen_inputs':len(lock['files']),
            'prior_files_unchanged':len(original),'exact_matrix':True,'response_provenance_verified':True,
            'score_recomputed':True,'strong_rule_and_loop_equal':True,'wrong_certainty':wrong_certainty,
            'scope':'same-generator mechanism cases and six old-capture slices; no independent real incident claim'}
    dump(ROOT/'results/audit.json',output);print(json.dumps(output))


if __name__=='__main__':main()
