"""Independent replay accounting and frozen-input checks; no network."""
import gzip
import json

from adapter import ROOT,BASE
from common import load,dump,file_sha,digest,REPO,TOOLS
from freeze import verify
from score import score_row


def main():
    verify()
    lock=load(ROOT/'EVALUATION_FREEZE.json')
    for row in lock['files']:assert file_sha(ROOT/row['path'])==row['sha256'],row['path']
    for row in load(BASE/'ORIGINAL_MANIFEST.json')['files']:
        assert file_sha(REPO/row['path'])==row['sha256'],row['path']
    cases=load(BASE/'fixtures/public_cases.json');index=load(BASE/'fixtures/index.json');gold=load(BASE/'fixtures/gold.json')
    expected=set();methods=('original_rule','original_adaptive','tuned_static','tuned_conditional','proof_progress','cost_rollout')
    for cid,meta in index.items():
        if meta['split']!='evaluation':continue
        for library in (8,16,24):
            for budget in (8,24,64):
                for method in methods:expected.add(('main',cid,library,budget,method))
        for budget in (8,64):
            for method in ('tuned_conditional','cost_rollout'):expected.add(('leave_family_out_prior',cid,16,budget,method))
    seen=set();responses=0;unsupported=0
    with gzip.open(ROOT/'results/evaluation.jsonl.gz','rt',encoding='utf-8') as stream:
        for line in stream:
            row=json.loads(line);cid=row['case_id'];result=row['result'];task=cases[cid]['task']
            setting=(row['study'],cid,row['library'],row['budget'],row['method'])
            assert setting not in seen;seen.add(setting)
            assert digest(cases[cid])==row['public_input_digest']
            assert len(result['trace'])==result['queries']<=row['budget']
            assert sum(TOOLS[t['request']['tool']] for t in result['trace'])==result['relative_cost']
            for item in result['trace']:
                req,obs=item['request'],item['observation']
                original=cases[cid]['backend'].get(req['tool']+'/'+req['subject'])
                assert original is not None
                assert {k:v for k,v in obs.items() if k!='ref'}==original
                assert req['scope']==obs['scope']==task['scope']
                assert req['window']==obs['window']==task['window']
                assert req['version']==obs['version']==task['version']
                responses+=1
            values,details=score_row(row,cases[cid],gold[cid])
            assert values==row['metrics'] and details==row['target_scores']
            unsupported+=sum(d['wrong_certainty'] for d in details)
    assert seen==expected,(len(expected-seen),len(seen-expected))
    for family,setting in lock['prior_stress'].items():
        assert all(index[cid]['split']=='development' and index[cid]['family']!=family for cid in setting['training_case_ids'])
    result={'runs':len(seen),'exact_matrix':True,'responses_match_frozen_backend':responses,
        'independent_scores_recomputed':True,'unsupported_determinate_answers':unsupported,
        'e2_frozen_files_unchanged':47,'original_files_unchanged':192,'prior_stress_exclusion_checked':True,
        'scope':'post-hoc reuse of known synthetic E2; no new incident or novelty claim'}
    dump(ROOT/'results/audit.json',result);print(json.dumps(result))


if __name__=='__main__':main()
