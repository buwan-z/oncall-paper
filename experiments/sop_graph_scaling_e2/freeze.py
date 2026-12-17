"""Freeze source, protocol and data before the synthetic evaluation split."""
from __future__ import annotations

import argparse

from common import ROOT, LIBRARIES, BUDGETS, MAIN_METHODS, ABLATIONS, dump, load, file_sha


def verify(runtime=False):
    lock = load(ROOT/'FREEZE.json')
    for row in lock['files']:
        if runtime and row['path'] == 'fixtures/gold.json':
            continue
        if file_sha(ROOT/row['path']) != row['sha256']:
            raise ValueError('Frozen input changed: ' + row['path'])
    return lock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        print({'frozen_files': len(verify()['files']), 'valid': True})
        return
    if (ROOT/'FREEZE.json').exists():
        raise SystemExit('Freeze already exists; retain it and create a new experiment version for changes.')
    rows = []
    for p in sorted(ROOT.rglob('*')):
        if not p.is_file() or any(x in p.relative_to(ROOT).parts for x in ('results', '__pycache__')):
            continue
        if p.name == 'REPORT.md':
            continue  # Derived from scores, not a preregistered experiment input.
        rows.append({'path': str(p.relative_to(ROOT)), 'sha256': file_sha(p)})
    dump(ROOT/'FREEZE.json', {'version': 'e2-v1', 'libraries': LIBRARIES, 'budgets': BUDGETS,
         'main_methods': MAIN_METHODS, 'ablations': ABLATIONS,
         'ablation_settings': {'library': 16, 'budget': 64}, 'files': rows,
         'scope': 'Frozen same-generator controlled mechanism evaluation; not unseen incidents.'})
    print({'frozen_files': len(rows), 'version': 'e2-v1'})


if __name__ == '__main__':
    main()
