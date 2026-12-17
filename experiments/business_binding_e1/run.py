"""Execute binding and a local endpoint-identity probe. Does not read gold."""
import argparse
import json
import time
from pathlib import Path

from binders import KEYS, METHODS

ROOT = Path(__file__).resolve().parent


def probe(binding, deployment):
    """A local simulated identity observation, never a network connection."""
    requested = {k: binding[k] for k in KEYS}
    matching = [row for row in deployment if all(row[k] == requested[k] for k in KEYS)]
    return {'request': requested, 'window': binding['window'], 'local_simulated_tool': True,
            'observed_identity': matching[0] if matching else None,
            'error': None if matching else 'no_matching_deployment_record'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'results/runs.json')
    args = parser.parse_args()
    public = json.loads((ROOT / 'fixtures/public_cases.json').read_text())
    backend = json.loads((ROOT / 'fixtures/probe_backend.json').read_text())
    results = []
    started = time.perf_counter()
    for case_id, data in public.items():
        for method, factory in METHODS.items():
            t0 = time.perf_counter()
            binder = factory(data['graph'])
            prepared = time.perf_counter()
            result = binder.bind(data['task'])
            bound = time.perf_counter()
            queries = [probe(result['bindings'][0], backend[case_id])] if result['status'] == 'RESOLVED' else []
            results.append({'case_id': case_id, 'method': method, 'result': result,
                            'probe_trace': queries, 'prepare_seconds': prepared - t0,
                            'bind_seconds': bound - prepared})
            if hasattr(binder, 'close'):
                binder.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'experiment': 'E1 offline mechanical binding and historical compatibility',
                                      'wall_seconds': time.perf_counter() - started, 'network_requests': 0,
                                      'results': results}, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'rows': len(results), 'wall_seconds': time.perf_counter() - started, 'network_requests': 0}))


if __name__ == '__main__':
    main()
