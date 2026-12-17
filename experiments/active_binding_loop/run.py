"""Evaluator owns fixture identities and tool backend; methods see neither gold nor index."""
import argparse
import gzip
import json
import time
from pathlib import Path

from common import ROOT, METHODS, BUDGETS, load, digest
from engine import run
from runtime import ReplayBackend
from freeze import verify


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'results/runs.jsonl.gz')
    parser.add_argument('--development-only',action='store_true');args=parser.parse_args()
    if args.output.exists():raise SystemExit('Output already exists. Choose a new --output to preserve it.')
    if not args.development_only:verify()
    public,backends,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','index')]
    sop=load(ROOT/'sop.json');started=time.perf_counter();rows=0
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(args.output,'wt',encoding='utf-8') as stream:
        for cid,case in public.items():
            if args.development_only and index[cid]['split']!='development':continue
            for budget in BUDGETS:
                for method in METHODS:
                    backend=ReplayBackend(backends[cid])
                    result=run(case,sop,backend,method,budget)
                    assert len(backend.calls)==result['queries']
                    row={'case_id':cid,'split':index[cid]['split'],'method':method,'budget':budget,
                         'public_digest':digest(case),'result':result}
                    stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n');rows+=1
    print({'runs':rows,'seconds':time.perf_counter()-started,'network_calls':0,'output':str(args.output)})


if __name__=='__main__':main()
