"""Run the frozen offline E5 protocol. No model or production access."""
from __future__ import annotations

import argparse
import hashlib
import time
from collections import defaultdict
from common import ROOT, dump, load
from planner import METHODS, run_case

BUDGETS = (4, 8, 12, 16)


def verify(fixtures):
    manifest = load(fixtures / "manifest.json")
    groups = ((fixtures, manifest["artifacts"]), (ROOT, manifest["protocol"]), (ROOT, manifest["captures"]))
    for root, expected in groups:
        for name, sha in expected.items():
            if hashlib.sha256((root / name).read_bytes()).hexdigest() != sha:
                raise ValueError(f"frozen checksum mismatch: {name}")
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=type(ROOT), default=ROOT / "fixtures")
    parser.add_argument("--output", type=type(ROOT), default=ROOT / "results" / "runs.json")
    parser.add_argument("--split", choices=("development", "test"), default="test")
    args = parser.parse_args()
    verify(args.fixtures)
    tasks, observations = (load(args.fixtures / name) for name in ("tasks.json", "observations.json"))
    # The launcher uses the manifest index to select cases. The planner receives only case task and tools.
    splits = load(args.fixtures / "index.json")
    rows, duration = [], defaultdict(float)
    for case in sorted(case for case, split in splits.items() if split == args.split):
        for budget in BUDGETS:
            for method in METHODS:
                start = time.perf_counter()
                result = run_case(tasks[case], observations[case], method, budget)
                duration[method] += time.perf_counter() - start
                rows.append({"case": case, "budget": budget, "result": result})
    dump(args.output, {"split": args.split, "mode": "deterministic_replay", "rows": rows,
                       "offline_seconds_by_method": dict(duration)})
    print(f"{args.split}: {len(rows)} trajectories, {len(rows)//(len(METHODS)*len(BUDGETS))} tasks")


if __name__ == "__main__":
    main()
