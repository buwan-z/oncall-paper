from __future__ import annotations

import copy
import unittest

from adapter import BASE, execute, base_engine
from common import load, PRIORITY
from policies import static_policy,conditional_rule,proof_policy
from model import World,Rollout
from score import score_row
from freeze import verify as verify_e2


class PlanningChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases=load(BASE/'fixtures/public_cases.json');cls.index=load(BASE/'fixtures/index.json')
        cls.gold=load(BASE/'fixtures/gold.json')
        cls.sops=sorted((load(p) for p in (BASE/'sops').glob('*.json')),key=lambda s:s['order'])[:16]
        cls.reps=[(cid,p) for cid,p in cls.cases.items() if cls.index[cid]['split']=='development' and cls.index[cid]['candidates']==1]

    def test_read_only_adapter_without_selector_matches_frozen_executor(self):
        for cid,p in self.reps[::5]:
            a=execute(p,self.sops,'rule_graph',64);b=base_engine.run(p,self.sops,'rule_graph',64)
            self.assertEqual(a['targets'],b['targets']);self.assertEqual(a['queries'],b['queries'])

    def test_bad_selector_cannot_invent_an_action(self):
        p=self.reps[1][1]
        for invalid in (-1,10000,'source',True):
            with self.assertRaises(ValueError):execute(p,self.sops,'rule_graph',64,selector=lambda *args:invalid)

    def test_selector_receives_only_observed_prefix(self):
        p=copy.deepcopy(self.reps[1][1]);history=[]
        def selector(choices,task,observed):
            self.assertNotIn('backend',task);self.assertNotIn('family',task);self.assertNotIn('expected',task)
            self.assertTrue(all(set(o)=={'target','ctx','facts'} for o in observed))
            if not history:self.assertTrue(all(not o['facts'] for o in observed))
            history.append(1)
            return static_policy(list(PRIORITY))(choices,task,observed)
        execute(p,self.sops,'rule_graph',64,selector=selector)
        self.assertTrue(history)

    def test_simulator_matches_actual_cost_for_static_and_conditional_orders(self):
        for cid,p in self.reps:
            world=World(p,self.sops)
            orders=[tuple(PRIORITY),('client','session','rule','source','ws','registry','source_summary','stream','discovery','field_policy')]
            for order in orders:
                for branch in (False,True):
                    selector=conditional_rule(order) if branch else static_policy(order)
                    real=execute(p,self.sops,'rule_graph',64,selector=selector)
                    self.assertEqual(real['queries'],world.follow(0,order,branch),(cid,branch))

    def test_new_policies_preserve_independent_support(self):
        worlds=[World(p,self.sops) for cid,p in self.reps]
        rollout=Rollout(worlds,tuple(PRIORITY),True,depth=2)
        for cid,p in self.reps:
            for selector in (proof_policy(1,1),rollout):
                r=execute(p,self.sops,'rule_graph',64,selector=selector)
                values,_=score_row({'result':r},p,self.gold[cid])
                self.assertTrue(values['tasks_correct'],cid)

    def test_unseen_prefix_falls_back_without_guessing_a_verdict(self):
        cid,p=self.reps[1]
        selector=Rollout([],tuple(PRIORITY),True,depth=2)
        r=execute(p,self.sops,'rule_graph',64,selector=selector)
        values,_=score_row({'result':r},p,self.gold[cid])
        self.assertTrue(values['tasks_correct']);self.assertEqual(selector.fallbacks,selector.calls)

    def test_frozen_e2_unchanged(self):
        self.assertEqual(len(verify_e2()['files']),47)


if __name__=='__main__':unittest.main(verbosity=2)
