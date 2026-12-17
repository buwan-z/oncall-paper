"""Streaming experiment harness. Never supplies labels/metadata to a method."""
from __future__ import annotations

import argparse
import gzip
import json
import time

from common import ROOT, LIBRARIES, BUDGETS, MAIN_METHODS, ABLATIONS, load, digest
from engine import run
from freeze import verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', choices=('development', 'evaluation'), default='development')
    parser.add_argument('--output', type=str)
    args = parser.parse_args()
    from pathlib import Path
    output = Path(args.output) if args.output else ROOT/'results'/f'{args.split}.jsonl.gz'
    if output.exists():
        raise SystemExit('Output exists; choose a new --output to preserve recorded runs.')
    if args.split == 'evaluation':
        verify(runtime=True)
    cases = load(ROOT/'fixtures/public_cases.json')
    index = load(ROOT/'fixtures/index.json')
    sops = sorted((load(p) for p in (ROOT/'sops').glob('*.json')), key=lambda s: s['order'])
    selected = [(ident, p) for ident, p in cases.items() if index[ident]['split'] == args.split]
    output.parent.mkdir(parents=True, exist_ok=True)
    started, rows = time.perf_counter(), 0
    # Stable rotation avoids assigning every offline timing measurement the same position.
    with gzip.open(output, 'wt', encoding='utf-8') as stream:
        for case_number, (ident, public) in enumerate(selected):
            for library in LIBRARIES:
                for budget in BUDGETS:
                    offset = (case_number + library + budget) % len(MAIN_METHODS)
                    methods = MAIN_METHODS[offset:] + MAIN_METHODS[:offset]
                    if library == 16 and budget == 64:
                        methods += ABLATIONS
                    for method in methods:
                        result = run(public, sops[:library], method, budget)
                        row = {'case_id': ident, 'split': args.split, 'library': library, 'budget': budget,
                               'method': method, 'public_input_digest': digest(public), 'result': result}
                        stream.write(json.dumps(row, ensure_ascii=False, separators=(',', ':'))+'\n')
                        rows += 1
            if (case_number+1) % 24 == 0:
                print(json.dumps({'cases_completed': case_number+1, 'rows': rows,
                                  'elapsed_seconds': round(time.perf_counter()-started, 2)}), flush=True)
    print(json.dumps({'split': args.split, 'cases': len(selected), 'rows': rows,
                      'elapsed_seconds': time.perf_counter()-started, 'network_requests': 0, 'output': str(output)}))


if __name__ == '__main__':
    main()
