"""Hand-written cases and metamorphic checks, independent of fixture gold generation."""
import copy
import json
import random
import unittest

import contract_engine as engine
from selection import candidates, choose, states


def claim(typ='source_absent'):
    return {'type':typ,'scope':'scope','subject':{'device':'d','topic':'t','session':'s'},
            'window':{'start':0,'end':10},'threshold':2,'message_id':'m'}


def evidence(times=(),full=True):
    return {'id':'e','kind':'source_timeline','scope':'scope','subject':{'device':'d','topic':'t','session':'s'},
            'window':{'start':0,'end':10},'observation_point':'source_sender',
            'coverage':{'mode':'complete' if full else 'partial','attested':full},'data':{'times':list(times)}}


class MechanismTests(unittest.TestCase):
    def test_positive_event_refutes_absence_even_from_partial_capture(self):
        self.assertEqual(engine.contract_check(claim(),[evidence([5],False)])['status'],'REFUTED')

    def test_empty_sample_does_not_prove_absence(self):
        self.assertEqual(engine.contract_check(claim(),[evidence([],False)])['status'],'UNKNOWN')
        self.assertEqual(engine.contract_check(claim(),[evidence([],True)])['status'],'SUPPORTED')

    def test_sample_gap_cannot_become_complete_stream_gap(self):
        full=evidence([i/10 for i in range(100)])
        sample=evidence([0,.1,.2,9.7,9.8,9.9],False)
        self.assertEqual(engine.contract_check(claim('source_gap_gt'),[full])['status'],'REFUTED')
        self.assertEqual(engine.contract_check(claim('source_gap_gt'),[sample])['status'],'UNKNOWN')

    def test_partial_window_does_not_cover_target(self):
        e=evidence([]);e['window']={'start':2,'end':8}
        self.assertEqual(engine.contract_check(claim(),[e])['status'],'UNKNOWN')

    def test_different_point_and_subject_are_rejected(self):
        for key in ['point','subject','scope']:
            e=evidence([])
            if key=='point':e['observation_point']='client'
            elif key=='subject':e['subject']['device']='other'
            else:e['scope']='other'
            self.assertEqual(engine.contract_check(claim(),[e])['status'],'UNKNOWN')

    def test_summary_lineage_and_exact_window(self):
        pool,stats=candidates([evidence([1,2,3])]);summary=next(e for e in pool if e['kind']=='source_stats')
        self.assertEqual(summary['data'],{'count':3,'max_adjacent_gap':1})
        self.assertEqual(summary['lineage']['scanned_events'],3)
        c=claim();c['window']={'start':4,'end':6}
        self.assertEqual(engine.contract_check(c,[summary])['reason'],'aggregate_window_mismatch')
        self.assertEqual(engine.contract_check(c,[evidence([1,2,3])])['status'],'SUPPORTED')

    def test_summary_not_created_from_sample(self):
        pool,_=candidates([evidence([1,9],False)])
        self.assertFalse(any(e['kind']=='source_stats' for e in pool))

    def test_contract_file_coverage_constraint_actually_controls_decision(self):
        old=copy.deepcopy(engine.CONTRACTS)
        try:
            engine.CONTRACTS['source_absent']['complete_coverage_for']=[]
            self.assertEqual(engine.contract_check(claim(),[evidence([],False)])['status'],'SUPPORTED')
        finally:
            engine.CONTRACTS.clear();engine.CONTRACTS.update(old)

    def test_joint_selection_preserves_shared_claims(self):
        task={'claims':[claim(),claim('source_gap_gt')],'raw_evidence':[evidence([i/10 for i in range(100)])]}
        pool,_=candidates(task['raw_evidence']);selected=choose(task,'joint_contract_selection',pool)
        self.assertEqual(selected['states'],states(task['claims'],task['raw_evidence']))
        self.assertTrue(any(e['kind']=='source_stats' for e in selected['selected_evidence']))

    def test_joint_and_full_rule_agree_under_event_and_id_permutation(self):
        rng=random.Random(119)
        for n in (0,1,2,10,100):
            events=[rng.random()*10 for _ in range(n)]
            e=evidence(events)
            for full in (True,False):
                e['coverage']={'mode':'complete' if full else 'partial','attested':full}
                for typ in ('source_absent','source_gap_gt'):
                    c=claim(typ);first=engine.contract_check(c,[e]);second=engine.handwritten_check(c,[e])
                    self.assertEqual((first['status'],first['reason']),second)
                    shuffled=copy.deepcopy(e);shuffled['id']='arbitrary';rng.shuffle(shuffled['data']['times'])
                    again=engine.contract_check(c,[shuffled])
                    self.assertEqual((first['status'],first['reason']),(again['status'],again['reason']))

    def test_conflicting_contracts_cannot_be_pruned_into_certainty(self):
        cases=json.loads((engine.ROOT/'fixtures/selection_public.json').read_text())
        task=cases['B05'];pool,_=candidates(task['raw_evidence'])
        for method in ('per_claim_rule','rule_union_prune','joint_contract_selection'):
            chosen=choose(task,method,pool)
            configs=[e for e in chosen['selected_evidence'] if e['kind']=='contract']
            self.assertEqual(len(configs),2)
            self.assertEqual(chosen['states'],[('UNKNOWN','conflicting_effective_contracts')])


if __name__=='__main__':unittest.main(verbosity=2)
