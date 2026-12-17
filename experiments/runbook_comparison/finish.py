"""Validate model coverage and combine completed, disjoint local checkpoints."""
from collections import Counter
from pathlib import Path

from cases import ROOT, dump, load
from run import LLM, MODEL_BUDGET


def collect(shards, sample):
    expected = {(case, method) for case in sample for method in LLM}
    results = {}
    for path in shards:
        for row in load(path):
            key = (row["case"], row["method"])
            if key not in expected or key in results or row["budget"] != MODEL_BUDGET:
                raise ValueError(f"unexpected or duplicate result: {key}")
            results[key] = row
    missing = expected - results.keys()
    return [results[key] for key in sorted(results)], missing


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser()
    parser.add_argument("--results", type=Path, default=ROOT / "results")
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    paths = [args.results / f"qwen_gpu{i}.json" for i in range(2)]
    rows, missing = collect(paths, load(ROOT / "fixtures" / "model_sample.json"))
    if missing and args.require_complete:
        raise SystemExit(f"missing {len(missing)} trajectories: {dict(Counter(method for _, method in missing))}")
    target = "qwen_complete.json" if not missing else "qwen_snapshot.json"
    dump(args.results / target, rows)
    print(f"{len(rows)} completed, {len(missing)} missing: {dict(Counter(method for _, method in missing))}")
