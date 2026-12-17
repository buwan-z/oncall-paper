"""Business binding and scoped, provenance-preserving runtime graph updates."""
from __future__ import annotations

import copy

from common import digest, encoded, request_key

RELATIONS = {'ATTACHED_TO': ('Client','ConsumerSession'),
             'HANDLED_BY': ('ConsumerSession','Instance'),
             'EFFECTIVE_RULE': ('ConsumerSession','RuleVersion')}
TOOL_RELATION = {'resolve_client':'ATTACHED_TO','resolve_handler':'HANDLED_BY','resolve_contract':'EFFECTIVE_RULE'}


class ReplayBackend:
    """The controller receives only this callable, never the response table."""
    def __init__(self, table):
        self._table = copy.deepcopy(table)
        self.calls = []

    def __call__(self, request):
        self.calls.append(copy.deepcopy(request))
        entry = self._table.get(request_key(request))
        if entry is None:
            return dict(request=request,execution='unavailable',scope=request['scope'],epoch=request['epoch'],
                        window=request['window'],complete=False,attested=False,missing_requirement='tool observation unavailable')
        if entry['request'] != request:raise ValueError('request digest collision')
        return copy.deepcopy(entry['response'])


def valid_envelope(record, task):
    w = record.get('window',{})
    return (record.get('execution')=='ok' and record.get('scope')==task['scope']
            and record.get('epoch')==task['epoch'] and record.get('complete') is True
            and record.get('attested') is True and record.get('fact_class')=='observed'
            and w.get('start',float('inf'))<=task['window']['start']
            and w.get('end',float('-inf'))>=task['window']['end'])


class Investigation:
    def __init__(self, task, graph):
        self.task = copy.deepcopy(task)
        self.nodes = {n['id']:copy.deepcopy(n) for n in graph['nodes']}
        self.assertions = []
        self.revision = 0
        self.samples = None
        self.sample_ref = None
        for a in graph['assertions']:
            if a.get('relation') in RELATIONS and self.valid_assertion(a,self.nodes):
                self.assertions.append(dict(copy.deepcopy(a), evidence_ref='initial/'+digest(a)[:16]))

    def valid_assertion(self, a, nodes):
        if not valid_envelope(a,self.task) or a.get('relation') not in RELATIONS:
            return False
        subject=nodes.get(a.get('subject')); kinds=RELATIONS[a['relation']]
        if not subject or subject['kind']!=kinds[0] or subject['scope']!=self.task['scope']:
            return False
        if not isinstance(a.get('objects'),list):return False
        for ident in a['objects']:
            obj=nodes.get(ident)
            if not obj or obj['kind']!=kinds[1] or obj['scope']!=self.task['scope']:return False
            attrs=obj['attrs']
            if kinds[1]=='ConsumerSession':
                if attrs.get('application')!=self.task['application']:return False
            elif kinds[1]=='RuleVersion':
                if (attrs.get('application'),attrs.get('device'),attrs.get('topic')) != (
                        self.task['application'],self.task['device'],self.task['topic']):return False
            elif kinds[1]=='Instance' and attrs.get('role')!='consumer':return False
        return True

    def links(self, subject, relation):
        records=[a for a in self.assertions if a['subject']==subject and a['relation']==relation]
        return sorted({x for a in records for x in a['objects']}),sorted({a['evidence_ref'] for a in records}),bool(records)

    def binding(self):
        task=self.task
        sessions=[]
        for n in self.nodes.values():
            if n['scope']!=task['scope'] or n['kind']!='ConsumerSession':continue
            a=n['attrs']
            if a.get('application')!=task['application']:continue
            if a.get('opened',float('-inf'))>=task['window']['end']:continue
            if a.get('closed') is not None and a['closed']<=task['window']['start']:continue
            sessions.append(n['id'])
        candidates={'session':sorted(sessions),'consumer':[],'contract':[]}
        values={'client':task['client']}
        refs={};status={};reasons={}
        selected,proof,known=self.links(task['client'],'ATTACHED_TO')
        if known:
            candidates['session']=[x for x in selected if x in sessions]
            refs['session']=proof
        if known and len(candidates['session'])==1:
            values['session']=candidates['session'][0];status['session']='RESOLVED'
        else:
            status['session']='AMBIGUOUS' if known and len(candidates['session'])>1 else 'UNKNOWN'
            reasons['session']='conflicting_client_connections' if known and len(candidates['session'])>1 else 'client_connection_unestablished'
        if 'session' in values:
            selected,proof,known=self.links(values['session'],'HANDLED_BY')
            candidates['consumer']=selected;refs['consumer']=proof
            if known and len(selected)==1:
                values['consumer']=selected[0];status['consumer']='RESOLVED'
            else:
                status['consumer']='AMBIGUOUS' if len(selected)>1 else 'UNKNOWN'
                reasons['consumer']='conflicting_handlers' if len(selected)>1 else 'handler_mapping_missing'
        else:
            status['consumer']='BLOCKED';reasons['consumer']='session_required'
        if 'consumer' in values:
            selected,proof,known=self.links(values['session'],'EFFECTIVE_RULE')
            candidates['contract']=selected;refs['contract']=proof
            if known and len(selected)==1:
                values['contract']=selected[0];status['contract']='RESOLVED'
            else:
                status['contract']='AMBIGUOUS' if len(selected)>1 else 'UNKNOWN'
                reasons['contract']='conflicting_effective_versions' if len(selected)>1 else 'effective_contract_unestablished'
        else:
            status['contract']='BLOCKED';reasons['contract']='consumer_required'
        if self.samples is not None:values['samples']=self.samples
        return {'values':values,'candidates':candidates,'status':status,'reasons':reasons,
                'evidence_refs':refs,'revision':self.revision}

    def request(self, tool, binding=None):
        b=binding or self.binding();v=b['values'];t=self.task
        if tool=='resolve_client':params={'client':t['client'],'application':t['application']}
        elif tool=='resolve_handler':params={'session':v['session']}
        elif tool in ('resolve_contract','read_samples'):
            params={'session':v['session'],'consumer':v['consumer'],'device':t['device'],'topic':t['topic']}
        else:raise ValueError(tool)
        return {'tool':tool,'scope':t['scope'],'epoch':t['epoch'],'window':t['window'],'params':params}

    def apply(self, request, response):
        """Atomic scoped update. Conflict evidence is retained, not overwritten."""
        if response.get('request')!=request:
            return {'accepted':False,'reason':'request_mismatch'}
        if not valid_envelope(response,self.task):
            return {'accepted':False,'reason':'observation_unavailable_or_scope_window_epoch_unattested'}
        ref='query/'+digest([request,response])[:20]
        if request['tool']=='read_samples':
            samples=response.get('samples')
            if not isinstance(samples,list):return {'accepted':False,'reason':'sample_list_missing'}
            self.samples=copy.deepcopy(samples);self.sample_ref=ref
            return {'accepted':True,'evidence_ref':ref,'kind':'observation','revision':self.revision}
        assertion=response.get('assertion',{})
        relation=TOOL_RELATION[request['tool']]
        subject=request['params'].get('client') if relation=='ATTACHED_TO' else request['params']['session']
        if assertion.get('subject')!=subject or assertion.get('relation')!=relation:
            return {'accepted':False,'reason':'relation_or_subject_mismatch'}
        nodes=copy.deepcopy(self.nodes);additions=[]
        for n in response.get('nodes',[]):
            if n.get('scope')!=self.task['scope'] or n.get('id') not in assertion.get('objects',[]):
                return {'accepted':False,'reason':'node_outside_requested_relation'}
            if n['id'] in nodes and nodes[n['id']]!=n:
                return {'accepted':False,'reason':'conflicting_node_definition'}
            if n['id'] not in nodes:additions.append(n['id'])
            nodes[n['id']]=copy.deepcopy(n)
        if not self.valid_assertion(assertion,nodes):
            return {'accepted':False,'reason':'invalid_relation_evidence'}
        self.nodes=nodes
        self.assertions.append(dict(copy.deepcopy(assertion),evidence_ref=ref))
        self.revision+=1
        return {'accepted':True,'evidence_ref':ref,'kind':'graph_patch','revision':self.revision,
                'relation':relation,'subject':subject,'objects':assertion['objects'],'added_nodes':additions}

    def verdict(self):
        b=self.binding();v=b['values']
        if any(k not in v for k in ('session','consumer','contract','samples')):
            return {'status':'UNKNOWN','reason':'binding_or_observation_incomplete','evidence_refs':[]}
        contract=self.nodes[v['contract']]['attrs'];allowed=set(contract['allowed_fields'])
        refs=sorted({r for values in b['evidence_refs'].values() for r in values}|{self.sample_ref})
        valid=[]
        for s in self.samples:
            if (s.get('device'),s.get('topic'))!=(self.task['device'],self.task['topic']):continue
            if not self.task['window']['start']<=s.get('t',float('-inf'))<self.task['window']['end']:continue
            if s.get('mode')!='filtered' or contract['mode']!='filtered':continue
            if not isinstance(s.get('fields'),list):continue
            valid.append(s)
        if any(set(s['fields'])-allowed for s in valid):
            return {'status':'FIELD_VIOLATION','reason':'observed_extra_fields_against_effective_version','evidence_refs':refs}
        if valid and all(s.get('fields_complete') is True for s in valid):
            return {'status':'FIELDS_COMPATIBLE','reason':'observed_complete_fields_within_effective_version','evidence_refs':refs}
        return {'status':'UNKNOWN','reason':'no_complete_qualifying_field_observation','evidence_refs':refs}
