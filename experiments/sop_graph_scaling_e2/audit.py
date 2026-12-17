"""Recompute accounting, frozen inputs, original file hashes and run coverage."""
from __future__ import annotations

import argparse
import ast
import gzip
import json
from collections import Counter
from pathlib import Path

from common import ROOT, REPO, MAIN_METHODS, ABLATIONS, LIBRARIES, BUDGETS, load, dump, digest, file_sha
from freeze import verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    frozen = verify()
    original = load(ROOT/'ORIGINAL_MANIFEST.json')['files']
    for row in original:
        assert file_sha(REPO/row['path']) == row['sha256'], row['path']
    public = load(ROOT/'fixtures/public_cases.json')
    index = load(ROOT/'fixtures/index.json')
    seen, splits, trace_count, graph_sql = set(), set(), 0, {}
    with gzip.open(args.input, 'rt', encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            cid, r = row['case_id'], row['result']
            setting = (cid, row['library'], row['budget'], row['method'])
            assert setting not in seen
            seen.add(setting)
            splits.add(row['split'])
            assert row['split'] == index[cid]['split']
            assert row['public_input_digest'] == digest(public[cid])
            assert len(r['trace']) == r['queries'] <= row['budget']
            assert sum(t['relative_cost'] for t in r['trace']) == r['relative_cost']
            assert sum(t['response_bytes'] for t in r['trace']) == r['response_bytes']
            task = public[cid]['task']
            for tr in r['trace']:
                req, obs = tr['request'], tr['observation']
                assert req['scope'] == obs['scope'] == task['scope']
                assert req['window'] == obs['window'] == task['window']
                assert req['version'] == obs['version'] == task['version']
                assert all('/' in owner for owner in tr['owners'])
                assert all(x not in obs for x in ('expected', 'family', 'intervention', 'gold'))
                trace_count += 1
            if row['method'] in ('rule_graph', 'rule_sql'):
                graph_sql[(cid, row['library'], row['budget'], row['method'])] = {
                    t: (a['binding_status'], a['bindings'], a['status']) for t, a in r['targets'].items()}
    expected = set()
    for cid, meta in index.items():
        if meta['split'] not in splits:
            continue
        for library in LIBRARIES:
            for budget in BUDGETS:
                for method in MAIN_METHODS:
                    expected.add((cid, library, budget, method))
        for method in ABLATIONS:
            expected.add((cid, 16, 64, method))
    assert seen == expected, ('missing', len(expected-seen), 'extra', len(seen-expected))
    for (cid, library, budget, method), value in graph_sql.items():
        if method == 'rule_graph':
            assert value == graph_sql[(cid, library, budget, 'rule_sql')], (cid, library, budget)
    forbidden = {'socket', 'requests', 'urllib', 'http', 'subprocess'}
    for p in ROOT.glob('*.py'):
        tree = ast.parse(p.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(a.name.split('.')[0] in forbidden for a in node.names), p.name
            if isinstance(node, ast.ImportFrom):
                assert (node.module or '').split('.')[0] not in forbidden, p.name
    result = {'runs_audited': len(seen), 'tool_responses_audited': trace_count,
              'original_files_unchanged': len(original), 'frozen_files_valid': len(frozen['files']),
              'complete_declared_matrix': True, 'graph_sql_results_equal': True,
              'scope_window_version_accounting': 'passed', 'network_imports': 0,
              'limitations': 'Structural audit; all worlds synthetic, no real fault generalization or LLM evaluation.'}
    dump(args.output, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
