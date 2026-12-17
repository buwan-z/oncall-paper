"""Read-only selector hook into the frozen E2 executor.

Only the choice of a legal next request changes. Binding, evidence semantics,
shared cache, budgets, stopping and outputs remain the original implementation.
Selectors return an index and never receive the current case's unseen backend.
"""
from __future__ import annotations

import ast
import copy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent/'sop_graph_scaling_e2'
sys.path.append(str(BASE))
import engine as base_engine


def external_select(selector, choices, task, observed):
    index = selector(copy.deepcopy(choices), copy.deepcopy(task), copy.deepcopy(observed))
    if type(index) is not int or not 0 <= index < len(choices):
        raise ValueError('selector must return an index into the legal actions')
    return choices[index]


def make_executor():
    tree = ast.parse((BASE/'engine.py').read_text())
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run')
    function.args.args.append(ast.arg(arg='selector'))
    function.args.defaults.append(ast.Constant(value=None))
    matches = []
    for node in ast.walk(function):
        if (isinstance(node, ast.If) and ast.unparse(node.test) == "method == 'full_sop'"
                and any(isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'selected' for t in s.targets) for s in node.body)):
            matches.append(node)
    if len(matches) != 1:
        raise ValueError('Frozen executor selection block changed')
    old = matches[0]
    original = copy.deepcopy(old)
    injected = ast.parse('''
if selector is not None:
    observed = [{'target': t, 'ctx': contexts[t['id']][0],
                 'facts': facts_for(contexts[t['id']][0], '')}
                for t in task['targets'] if binding_status[t['id']] == 'RESOLVED']
    selected = external_select(selector, choices, task, observed)
else:
    pass
''').body[0]
    injected.orelse = [original]
    old.test, old.body, old.orelse = injected.test, injected.body, injected.orelse
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    namespace = dict(vars(base_engine), external_select=external_select)
    exec(compile(module, str(ROOT/'<selector-hook>'), 'exec'), namespace)
    return namespace['run']


execute = make_executor()
