"""Run exactly the frozen E3 schedule after explicit batch authorization."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from materials import prompt

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'sop_graph_mvp'))
from llm_adapter import RealLLM


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT/'results/model_run.json')
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Output already exists. Refusing to overwrite or silently rerun paid calls.')
    schedule = json.loads((ROOT/'fixtures/schedule.json').read_text())
    cases = json.loads((ROOT/'fixtures/cases.json').read_text())
    reviewed = json.loads((ROOT/'results/prompt_preview.json').read_text())
    approved_prompts = {(r['task_id'], r['arm']): r['messages'] for r in reviewed['unique_prompts']}
    if len(schedule) != 48:
        raise SystemExit('Frozen schedule must contain exactly 48 requests.')
    model = RealLLM(max_requests=48, max_tokens=2400, timeout=60)
    endpoint, model_name, _ = model._configuration()
    if endpoint != 'https://api.deepseek.com/v1/chat/completions' or model_name != 'deepseek-flash':
        raise SystemExit('Configured endpoint/model differ from the reviewed batch.')
    rows, started = [], time.perf_counter()
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        data = {'experiment': 'E3 paired development evidence organization', 'planned_requests': 48,
                'max_tokens_per_request': 2400, 'automatic_retries': 0,
                'wall_seconds': time.perf_counter()-started, 'rows': rows, 'model_records': model.records,
                'input_hashes': {name: hashlib.sha256((ROOT/'fixtures'/name).read_bytes()).hexdigest()
                                 for name in ['cases.json', 'schedule.json']}}
        temporary = args.output.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
        temporary.replace(args.output)

    save()
    for entry in schedule:
        messages = prompt(cases[entry['task_id']], entry['arm'])
        if messages != approved_prompts[(entry['task_id'], entry['arm'])]:
            raise SystemExit('Runtime prompt differs from the reviewed preview; stopping before request.')
        tag = f'{entry["task_id"]}/{entry["arm"]}/repeat-{entry["repeat"]}'
        record = model.complete(messages, tag)
        rows.append(dict(entry, request_index=record['request_index']))
        save()
        print(json.dumps({'request': record['request_index'], 'tag': tag, 'error': record['error'],
                          'finish_reason': record['finish_reason'],
                          'status': (record['parsed'] or {}).get('status'), 'usage': record['usage']},
                         ensure_ascii=False), flush=True)
    print(json.dumps({'completed_requests': len(model.records), 'wall_seconds': time.perf_counter()-started}))


if __name__ == '__main__':
    main()
