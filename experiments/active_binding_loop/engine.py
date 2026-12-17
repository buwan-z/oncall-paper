"""Step needs -> legal repair -> scoped graph patch -> rebind -> resume SOP."""
from __future__ import annotations

import copy
import time

from common import request_key, encoded
from runtime import Investigation


def demand_plan(sop,binding):
    """Backward chain the SOP; emit only the first actionable unmet leaf."""
    providers={x['provides']:x for x in sop['steps']+sop['binding_providers']}
    def visit(value,path):
        if value in binding['values']:return None
        if value in path:return {'kind':'blocked','reason':'cyclic_requirement','path':path+[value]}
        step=providers.get(value)
        if step is None:return {'kind':'blocked','reason':'no_provider','path':path+[value]}
        for parent in step['requires']:
            need=visit(parent,path+[value])
            if need:return need
        if step['kind']=='evaluation':return {'kind':'evaluate','step':step['id'],'path':path+[value]}
        return {'kind':'query','tool':step['provider'],'slot':value,'step':step['id'],'path':path+[value]}
    return visit(sop['goal'],[])


def rule_plan(binding):
    """Procedural strong baseline, independent of the generic SOP traversal."""
    values=binding['values']
    for slot,tool in (('session','resolve_client'),('consumer','resolve_handler'),
                      ('contract','resolve_contract'),('samples','read_samples')):
        if slot not in values:
            return {'kind':'query','tool':tool,'slot':slot,'step':'fixed_rule/'+slot,'path':['field_verdict',slot]}
    return {'kind':'evaluate','step':'fixed_rule/acceptance','path':['field_verdict']}


def run(public,sop,tool_call,method='demand_loop',budget=8):
    if method not in ('static_graph','one_pass_repair','conditional_rule','demand_loop'):raise ValueError(method)
    started=time.perf_counter();state=Investigation(public['task'],public['graph'])
    initial=state.binding();trace=[{'event':'bind','binding':copy.deepcopy(initial)}]
    calls=[];attempted=set();stop=None;gaps=[]
    if method=='one_pass_repair':
        # One-shot preparation is a component control, not the strong baseline.
        pending=[];v=initial['values']
        if 'session' not in v:pending.append(('session','resolve_client'))
        if 'session' in v and 'consumer' not in v:pending.append(('consumer','resolve_handler'))
        if 'consumer' in v and 'contract' not in v:pending.append(('contract','resolve_contract'))
    while True:
        binding=state.binding()
        if method=='demand_loop':need=demand_plan(sop,binding)
        elif method=='one_pass_repair' and pending:
            slot,tool=pending.pop(0);need={'kind':'query','tool':tool,'slot':slot,'step':'initial_repair/'+slot,'path':[slot]}
        else:need=rule_plan(binding)
        trace.append({'event':'need','need':copy.deepcopy(need),'revision':state.revision})
        if need is None or need['kind']=='evaluate':
            stop='sop_evaluated';break
        if need['kind']=='blocked':
            gaps.append(need['reason']);stop='invalid_sop';break
        tool=need['tool']
        if method=='static_graph' and tool!='read_samples':
            gaps.append(binding['reasons'].get(need['slot'],'mapping_unavailable'));stop='repair_disabled';break
        if method=='one_pass_repair' and need['step'].startswith('fixed_rule/') and tool!='read_samples':
            gaps.append(binding['reasons'].get(need['slot'],'mapping_unavailable'));stop='one_pass_finished_with_gap';break
        if tool not in state.task['available_tools']:
            gaps.append('capability_missing/'+tool);stop='capability_missing';break
        req=state.request(tool,binding);key=request_key(req)
        if key in attempted:
            gaps.append(binding['reasons'].get(need['slot'],'unchanged_after_query'));stop='no_progress';break
        if len(calls)>=budget:
            gaps.append('budget_before/'+tool);stop='budget_exhausted';break
        before=copy.deepcopy(binding);attempted.add(key)
        response=tool_call(copy.deepcopy(req));patch=state.apply(req,response)
        calls.append({'request':req,'response':response,'patch':patch,'need':need})
        trace.append({'event':'query','index':len(calls),'request':req,'execution':response.get('execution')})
        trace.append({'event':'update','patch':copy.deepcopy(patch)})
        after=state.binding()
        trace.append({'event':'rebind','query_index':len(calls),'before':before,'after':copy.deepcopy(after)})
        if not patch['accepted']:
            gaps.append(patch['reason']);stop='invalid_or_unavailable_observation';break
    verdict=state.verdict()
    if verdict['status']=='UNKNOWN' and not gaps:gaps.append(verdict['reason'])
    result={'method':method,'status':verdict['status'],'reason':verdict['reason'],'evidence_refs':verdict['evidence_refs'],
            'initial_binding':initial,'binding':state.binding(),'gaps':gaps,'stop_reason':stop,
            'queries':len(calls),'graph_updates':state.revision,'calls':calls,'trace':trace,
            'response_bytes':sum(len(encoded(c['response'])) for c in calls),
            'offline_seconds':time.perf_counter()-started,'localization':'UNKNOWN'}
    return result
