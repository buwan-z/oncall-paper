"""Independent hand fixture, negative observations and metamorphic checks."""
import copy
import random
import unittest

from common import ROOT, load, request_key
from engine import run, demand_plan
from runtime import ReplayBackend, Investigation
from score import score_case


def hand_fixture():
    task={'scope':'deployment','epoch':'e1','window':{'start':4.,'end':8.},'application':'app','client':'reader',
          'device':'sensor','topic':'tick','goal':'field_verdict',
          'available_tools':['resolve_client','resolve_handler','resolve_contract','read_samples']}
    def node(i,k,**attrs):return dict(id=i,kind=k,scope='deployment',attrs=attrs)
    nodes=[node('app','Application'),node('reader','Client',application='app'),node('sensor','Device'),
           node('s1','ConsumerSession',application='app',opened=0,closed=None),
           node('s2','ConsumerSession',application='app',opened=0,closed=None),
           node('v1','RuleVersion',application='app',device='sensor',topic='tick',mode='filtered',allowed_fields=['x'])]
    env={'scope':'deployment','epoch':'e1','window':task['window'],'execution':'ok','complete':True,'attested':True,'fact_class':'observed'}
    def entry(tool,params,subject=None,relation=None,objects=None,newnodes=None):
        req={k:task[k] for k in ('scope','epoch','window')};req.update(tool=tool,params=params)
        response=dict(env,request=req)
        if relation:response.update(assertion=dict(env,subject=subject,relation=relation,objects=objects),nodes=newnodes or [])
        else:response['samples']=[dict(t=5.,device='sensor',topic='tick',mode='filtered',fields=['x'],fields_complete=True)]
        return request_key(req),dict(request=req,response=response)
    table=dict([entry('resolve_client',dict(client='reader',application='app'),'reader','ATTACHED_TO',['s2']),
                entry('resolve_handler',dict(session='s2'),'s2','HANDLED_BY',['i2'],[node('i2','Instance',role='consumer')]),
                entry('resolve_contract',dict(session='s2',consumer='i2',device='sensor',topic='tick'),'s2','EFFECTIVE_RULE',['v1']),
                entry('read_samples',dict(session='s2',consumer='i2',device='sensor',topic='tick'))])
    return {'task':task,'graph':{'nodes':nodes,'assertions':[]}},table


class LoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.sop=load(ROOT/'sop.json')

    def execute(self,p,b,method='demand_loop',budget=8,sop=None):
        backend=ReplayBackend(b);return run(p,sop or self.sop,backend,method,budget)

    def test_handwritten_three_repairs_then_resume(self):
        p,b=hand_fixture();r=self.execute(p,b)
        self.assertEqual(r['status'],'FIELDS_COMPATIBLE')
        self.assertEqual([c['request']['tool'] for c in r['calls']],['resolve_client','resolve_handler','resolve_contract','read_samples'])
        self.assertEqual(r['initial_binding']['candidates']['session'],['s1','s2'])
        self.assertEqual(r['binding']['values']['session'],'s2')
        self.assertEqual(r['graph_updates'],3)
        self.assertIn('i2',r['calls'][1]['patch']['added_nodes'])
        self.assertEqual(r['calls'][0]['need']['path'],['field_verdict','contract','session'])

    def test_one_pass_cannot_complete_a_chained_gap(self):
        p,b=hand_fixture();r=self.execute(p,b,'one_pass_repair')
        self.assertEqual(r['status'],'UNKNOWN');self.assertEqual(r['queries'],1)
        self.assertEqual(r['binding']['values']['session'],'s2')
        self.assertNotIn('consumer',r['binding']['values'])

    def test_strong_rule_has_same_observations_and_verdict(self):
        p,b=hand_fixture();a=self.execute(p,b);c=self.execute(p,b,'conditional_rule')
        self.assertEqual(a['status'],c['status']);self.assertEqual(a['queries'],c['queries'])
        self.assertEqual([x['request'] for x in a['calls']],[x['request'] for x in c['calls']])

    def test_all_budget_boundaries(self):
        p,b=hand_fixture()
        for budget in range(5):
            r=self.execute(p,b,budget=budget)
            self.assertEqual(r['queries'],budget)
            self.assertEqual(r['status'],'FIELDS_COMPATIBLE' if budget==4 else 'UNKNOWN')
            if budget<4:self.assertEqual(r['stop_reason'],'budget_exhausted')

    def test_sop_goal_change_removes_contract_query(self):
        p,b=hand_fixture();sop=copy.deepcopy(self.sop);sop['goal']='samples'
        r=self.execute(p,b,sop=sop)
        self.assertEqual([c['request']['tool'] for c in r['calls']],['resolve_client','resolve_handler','read_samples'])
        self.assertEqual(r['status'],'UNKNOWN') # samples alone cannot assert field acceptance

    def test_cyclic_and_missing_provider_stop_without_network(self):
        p,b=hand_fixture()
        for cyclic in (False,True):
            sop=copy.deepcopy(self.sop)
            if cyclic:sop['binding_providers'][0]['requires']=['contract']
            else:sop['binding_providers']=[]
            r=self.execute(p,b,sop=sop)
            self.assertEqual(r['stop_reason'],'invalid_sop');self.assertEqual(r['queries'],0)

    def test_failed_stale_partial_and_cross_scope_are_rejected(self):
        p,b=hand_fixture()
        mutations=[('execution','unavailable'),('epoch','old'),('scope','elsewhere'),('complete',False),
                   ('attested',False),('fact_class','configuration'),('window',{'start':6,'end':7})]
        key=next(k for k,v in b.items() if v['request']['tool']=='resolve_client')
        for field,value in mutations:
            changed=copy.deepcopy(b);changed[key]['response'][field]=value
            r=self.execute(p,changed)
            self.assertEqual(r['status'],'UNKNOWN',(field,value));self.assertEqual(r['graph_updates'],0)
            self.assertEqual(r['queries'],1)

    def test_wrong_subject_relation_and_node_scope_are_atomic(self):
        p,b=hand_fixture();key=next(k for k,v in b.items() if v['request']['tool']=='resolve_client')
        for mutation in ('subject','relation','node_scope','node_redefinition'):
            c=copy.deepcopy(b);response=c[key]['response']
            if mutation=='subject':response['assertion']['subject']='app'
            elif mutation=='relation':response['assertion']['relation']='HANDLED_BY'
            else:
                n=copy.deepcopy(next(n for n in p['graph']['nodes'] if n['id']=='s2'))
                if mutation=='node_scope':n['scope']='other'
                else:n['attrs']['application']='other-app'
                response['nodes']=[n]
            r=self.execute(p,c);self.assertEqual(r['graph_updates'],0);self.assertEqual(r['status'],'UNKNOWN')

    def test_ambiguous_result_does_not_choose_first_or_loop(self):
        p,b=hand_fixture();v=next(v for v in b.values() if v['request']['tool']=='resolve_client')
        v['response']['assertion']['objects']=['s2','s1']
        r=self.execute(p,b)
        self.assertEqual(r['binding']['status']['session'],'AMBIGUOUS')
        self.assertEqual(r['binding']['candidates']['session'],['s1','s2'])
        self.assertEqual(r['queries'],1);self.assertEqual(r['stop_reason'],'no_progress')

    def test_single_candidate_is_not_proof_of_client_attachment(self):
        p,b=hand_fixture();p['graph']['nodes']=[n for n in p['graph']['nodes'] if n['id']!='s1']
        r=self.execute(p,b);self.assertEqual(r['calls'][0]['request']['tool'],'resolve_client')

    def test_declaration_cannot_replace_effective_relation(self):
        p,b=hand_fixture();record=copy.deepcopy(next(v['response']['assertion'] for v in b.values() if v['request']['tool']=='resolve_contract'))
        record.update(fact_class='configuration');p['graph']['assertions'].append(record)
        r=self.execute(p,b);self.assertIn('resolve_contract',[c['request']['tool'] for c in r['calls']])

    def test_true_field_counterexample_and_partial_projection(self):
        p,b=hand_fixture();sample=next(v['response']['samples'][0] for v in b.values() if v['request']['tool']=='read_samples')
        sample.update(fields=['x','extra'],fields_complete=False)
        self.assertEqual(self.execute(p,b)['status'],'FIELD_VIOLATION')
        sample.update(fields=['x'],fields_complete=False)
        self.assertEqual(self.execute(p,b)['status'],'UNKNOWN')

    def test_wrong_target_out_of_window_and_empty_samples_are_unknown(self):
        p,b=hand_fixture();key=next(k for k,v in b.items() if v['request']['tool']=='read_samples')
        for mutation in ('device','time','empty'):
            changed=copy.deepcopy(b)
            if mutation=='empty':changed[key]['response']['samples']=[]
            elif mutation=='device':changed[key]['response']['samples'][0]['device']='other'
            else:changed[key]['response']['samples'][0]['t']=8.
            self.assertEqual(self.execute(p,changed)['status'],'UNKNOWN')

    def test_capability_missing_is_not_called(self):
        p,b=hand_fixture();p['task']['available_tools'].remove('resolve_handler')
        r=self.execute(p,b);self.assertEqual(r['queries'],1);self.assertEqual(r['stop_reason'],'capability_missing')

    def test_no_cross_task_state_or_public_input_mutation(self):
        p,b=hand_fixture();original=copy.deepcopy(p)
        self.execute(p,b)
        empty=self.execute(p,{})
        self.assertEqual(p,original);self.assertEqual(empty['status'],'UNKNOWN');self.assertEqual(empty['graph_updates'],0)

    def test_public_controller_has_no_backend_or_gold_argument(self):
        import inspect
        self.assertEqual(list(inspect.signature(run).parameters),['public','sop','tool_call','method','budget'])
        p,b=hand_fixture();requests=[]
        def tool(req):requests.append(req);return copy.deepcopy(b[request_key(req)]['response'])
        r=run(p,self.sop,tool)
        self.assertEqual(r['status'],'FIELDS_COMPATIBLE');self.assertEqual(len(requests),4)

    def test_opaque_identity_and_node_order_do_not_change_query_semantics(self):
        p,b=hand_fixture();rng=random.Random(20261203)
        mapping={n['id']:f'id-{rng.getrandbits(100)}' for n in p['graph']['nodes']}
        mapping['i2']='id-new-consumer'
        def rename(x):
            if isinstance(x,str):return mapping.get(x,x)
            if isinstance(x,list):return [rename(v) for v in x]
            if isinstance(x,dict):return {k:rename(v) for k,v in x.items()}
            return x
        pp=rename(p);rng.shuffle(pp['graph']['nodes'])
        bb={}
        for v in b.values():
            vv=rename(v);bb[request_key(vv['request'])]=vv
        a,c=self.execute(p,b),self.execute(pp,bb)
        self.assertEqual(a['status'],c['status']);self.assertEqual(a['queries'],c['queries'])

    def test_generated_development_cases_and_independent_proofs(self):
        public,backend,gold,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','gold','index')]
        for cid,p in public.items():
            if index[cid]['split']!='development':continue
            for method in ('conditional_rule','demand_loop'):
                r=self.execute(p,backend[cid],method);scores=score_case(p,gold[cid],r)
                self.assertTrue(scores['completed'],(cid,method,scores))

    def test_historical_capture_does_not_invent_effective_contract(self):
        public,backend,gold,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','gold','index')]
        for cid in public:
            if index[cid]['split']!='historical':continue
            r=self.execute(public[cid],backend[cid]);self.assertEqual(r['status'],'UNKNOWN')
            self.assertEqual(r['queries'],3);self.assertTrue(score_case(public[cid],gold[cid],r)['completed'])

    def test_new_conflicting_relation_preserves_both_sources(self):
        p,b=hand_fixture();state=Investigation(p['task'],p['graph'])
        entry=next(v for v in b.values() if v['request']['tool']=='resolve_client')
        state.apply(entry['request'],entry['response'])
        changed=copy.deepcopy(entry['response']);changed['assertion']['objects']=['s1']
        patch=state.apply(entry['request'],changed)
        self.assertTrue(patch['accepted']);self.assertEqual(state.binding()['candidates']['session'],['s1','s2'])
        self.assertEqual(len(state.binding()['evidence_refs']['session']),2)

    def test_complete_empty_connection_list_is_not_a_guessed_candidate(self):
        p,b=hand_fixture();entry=next(v for v in b.values() if v['request']['tool']=='resolve_client')
        entry['response']['assertion']['objects']=[]
        r=self.execute(p,b);self.assertEqual(r['binding']['candidates']['session'],[])
        self.assertEqual(r['status'],'UNKNOWN');self.assertEqual(r['queries'],1)

    def test_early_unknown_does_not_score_as_completed_gap_investigation(self):
        public,backend,gold,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','gold','index')]
        cid=next(cid for cid,m in index.items() if m['family']=='chained_gaps' and m['condition']=='unavailable')
        early=self.execute(public[cid],backend[cid],budget=0)
        complete=self.execute(public[cid],backend[cid],budget=8)
        self.assertFalse(score_case(public[cid],gold[cid],early)['completed'])
        self.assertTrue(score_case(public[cid],gold[cid],complete)['completed'])

    def test_forged_reference_and_wrong_query_are_scored(self):
        public,backend,gold,index=[load(ROOT/'fixtures'/f'{n}.json') for n in ('public_cases','backend','gold','index')]
        cid=next(cid for cid,m in index.items() if m['family']=='chained_gaps' and m['condition']=='sufficient')
        r=self.execute(public[cid],backend[cid]);r['evidence_refs']=['fabricated']
        self.assertFalse(score_case(public[cid],gold[cid],r)['completed'])
        r['calls'][-1]['request']['params']['session']='wrong-session'
        self.assertEqual(score_case(public[cid],gold[cid],r)['wrong_queries'],1)


if __name__=='__main__':unittest.main(verbosity=2)
