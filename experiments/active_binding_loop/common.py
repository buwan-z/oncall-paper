"""Serialization and paths; no evaluation labels in runtime modules."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
METHODS = ('static_graph', 'one_pass_repair', 'conditional_rule', 'demand_loop')
BUDGETS = (0, 1, 2, 3, 4, 8)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def request_key(request):
    return digest(request)
