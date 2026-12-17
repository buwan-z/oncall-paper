"""Shared serialization and experiment constants; no reference answers here."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
FAMILIES = ('target_mismatch', 'source_inactive', 'session_unavailable',
            'old_contract', 'content_violation', 'idle_reconnect',
            'control_error_with_reception', 'insufficient_evidence')
LIBRARIES = (8, 16, 24)
BUDGETS = (8, 24, 64)
MAIN_METHODS = ('full_sop', 'rule_graph', 'rule_sql', 'adaptive')
ABLATIONS = ('without_binding_constraints', 'without_sop', 'without_sharing')
TOOLS = {'session': 1, 'rule': 1, 'registry': 1, 'ws': 2, 'source': 2,
         'source_summary': 1, 'client': 1, 'stream': 2, 'discovery': 1,
         'field_policy': 1}
PRIORITY = {t: i for i, t in enumerate(('session', 'rule', 'registry', 'ws',
            'source_summary', 'source', 'client', 'stream', 'discovery', 'field_policy'))}
KEYS = ('application', 'rule', 'channel', 'device', 'session', 'consumer')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
