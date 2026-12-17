"""Capture each family and layout in its own Docker network using local images."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import run

from common import ROOT

CAPTURED_FAMILIES = ("F01", "F02", "F03", "F05", "F09", "F13")


def capture(task):
    family, layout, output = task
    command = [str(ROOT / "build" / "capture"), "-family", family, "-layout", str(layout),
               "-output", str(output)]
    process = run(command, check=False, capture_output=True, text=True, timeout=80)
    if process.returncode:
        raise RuntimeError(f"{family}/{layout}: {process.stderr.strip()}")
    return output.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "captures")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    tasks = [(family, layout, args.output / f"{family}-{layout}.json")
             for family in CAPTURED_FAMILIES for layout in range(3)]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for name in pool.map(capture, (task for task in tasks if not task[2].exists())):
            print(name, flush=True)
