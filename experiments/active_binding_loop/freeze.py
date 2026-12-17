"""Immutable inputs and code for the controlled loop experiment."""
from pathlib import Path
import argparse

from common import ROOT, dump, load, file_sha


def verify():
    lock=load(ROOT/'FREEZE.json')
    for row in lock['files']:
        if file_sha(ROOT/row['path'])!=row['sha256']:raise ValueError('Frozen input changed: '+row['path'])
    return lock


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    if args.check:
        print({'frozen_files':len(verify()['files']),'valid':True});return
    if (ROOT/'FREEZE.json').exists():raise SystemExit('Freeze exists; create a new version for modifications.')
    files=[]
    for p in sorted(ROOT.rglob('*')):
        if not p.is_file() or any(x in p.relative_to(ROOT).parts for x in ('results','__pycache__')):continue
        if p.name in ('REPORT.md','WALKTHROUGH.md'):continue
        files.append({'path':str(p.relative_to(ROOT)),'sha256':file_sha(p)})
    dump(ROOT/'FREEZE.json',{'version':'active-binding-loop-v1','files':files,
        'scope':'controlled mechanism and conservative old capture replay; no new independent real incidents'})
    print({'frozen_files':len(files)})


if __name__=='__main__':main()
