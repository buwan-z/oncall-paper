"""Create explicit reference cases from frozen captures and labeled mechanical interventions."""
import copy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OLD = ROOT.parent/'evidence_organization_e3'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def main():
    old = json.loads((OLD/'fixtures/cases.json').read_text())
    public, gold, origins = {}, {}, []
    def source(case_id):
        case=old[case_id];task=case['task'];rows={r['tool']:r['payload'] for r in case['records']}
        subject=dict(device=task['anchors']['device'],topic=task['anchors']['topic'],session=task['anchors']['session'])
        common={'scope':task['scope'],'subject':subject,'window':copy.deepcopy(task['window']),
                'coverage':{'mode':'complete','attested':True,'basis':'controlled sender ledger, not physical-device completeness'}}
        return case,rows,common
    _,control,base=source('T03')
    _,field,field_base=source('T05')
    def evidence(common, ident, kind, point, data, coverage=None):
        obj=copy.deepcopy(common);obj.update(id=ident,kind=kind,observation_point=point,data=copy.deepcopy(data))
        if coverage:obj['coverage']=coverage
        return obj
    src=evidence(base,'e-source','source_timeline','source_sender',{'times':control['source']['send_times']})
    projected=copy.deepcopy(src);projected.update(id='e-projected')
    projected['data']['times']=[r['send_started'] for r in control['source']['source_ledger']]
    projected['coverage']={'mode':'partial','attested':False,'basis':'content witnesses only; no absence guarantee'}
    first=control['ws']['observations'][0]
    item=next(i for i in first['data'] if i['device_name']==base['subject']['device'])
    ws=evidence(base,'e-ws','ws_message','client_ws',{'t':first['_observed_elapsed'],'message_id':'msg-1','fields':list(item['device_msg']),'fields_complete':True},
                {'mode':'partial','attested':False,'basis':'projected received sample'})
    ffirst=field['ws']['observations'][0];fitem=ffirst['data'][0]
    bad_message=evidence(field_base,'e-field-message','ws_message','client_ws',
                         {'t':ffirst['_observed_elapsed'],'message_id':'msg-2','fields':list(fitem['device_msg']),'fields_complete':True},
                         {'mode':'partial','attested':False,'basis':'projected received sample'})
    cfg=evidence(field_base,'e-contract','contract','session_configuration',
                 {'effective':True,'allowed_fields':field['rule']['rule']['device_fields'],
                  'basis':'controlled static contract assumption; not measured production version'})
    def claim(common, typ, **more):
        return dict(scope=common['scope'],subject=copy.deepcopy(common['subject']),window=copy.deepcopy(common['window']),type=typ,**more)
    def add(ident, c, es, status, reason, provenance):
        public[ident]={'claim':copy.deepcopy(c),'evidence':copy.deepcopy(es)}
        gold[ident]={'status':status,'reason':reason}
        origins.append({'id':ident,'source_kind':provenance})
    gap=claim(base,'source_gap_gt',threshold=2.0)
    absent=claim(base,'source_absent');absent['window']={'start':14.,'end':18.}
    add('A01',gap,[src],'REFUTED','complete_adjacent_gap','historical_controlled_sender_replay')
    add('A02',gap,[projected],'UNKNOWN','coverage_not_complete','historical_projected_witnesses')
    add('A03',absent,[projected],'UNKNOWN','coverage_not_complete','historical_projected_witnesses')
    add('A04',absent,[src],'REFUTED','positive_event_witness','historical_controlled_sender_replay')
    zero=copy.deepcopy(src);zero['id']='e-zero';zero['data']['times']=[]
    add('A05',claim(base,'source_absent'),[zero],'SUPPORTED','complete_zero_observation','synthetic_complete_zero_window')
    sparse_zero=copy.deepcopy(zero);sparse_zero['coverage']={'mode':'partial','attested':False}
    add('A06',claim(base,'source_absent'),[sparse_zero],'UNKNOWN','coverage_not_complete','synthetic_incomplete_zero_window')
    client=copy.deepcopy(src);client['observation_point']='client';client['data']['times']=[14,18]
    add('A07',gap,[client],'UNKNOWN','no_matching_observation','synthetic_wrong_observation_point')
    wrong=copy.deepcopy(zero);wrong['subject']['device']='different-device'
    add('A08',claim(base,'source_absent'),[wrong],'UNKNOWN','no_matching_observation','synthetic_wrong_device')
    stale=copy.deepcopy(zero);stale['window']={'start':0,'end':1}
    add('A09',claim(base,'source_absent'),[stale],'UNKNOWN','no_matching_observation','synthetic_stale_window')
    narrow=copy.deepcopy(src);narrow['window']={'start':15,'end':17};narrow['data']['times']=[t for t in src['data']['times'] if 15<=t<17]
    add('A10',gap,[narrow],'UNKNOWN','coverage_not_complete','synthetic_partial_window_coverage')
    received=claim(base,'target_received_any')
    add('A11',received,[ws],'SUPPORTED','positive_event_witness','historical_projected_ws_sample')
    no_ws=evidence(base,'e-no-ws','ws_timeline','client_ws',{'times':[]},{'mode':'unavailable','attested':False})
    add('A12',received,[no_ws],'UNKNOWN','coverage_not_complete','synthetic_unavailable_ws')
    full_ws=copy.deepcopy(no_ws);full_ws['coverage']={'mode':'complete','attested':True}
    add('A13',received,[full_ws],'REFUTED','complete_zero_observation','synthetic_complete_no_reception')
    registry=evidence(base,'e-reg','registry','control_plane',{'status':503})
    add('A14',received,[registry],'UNKNOWN','no_matching_observation','historical_control_error_cannot_prove_reception')
    extra=claim(field_base,'unrequested_fields',message_id='msg-2')
    add('A15',extra,[bad_message,cfg],'SUPPORTED','extra_field_witness','historical_field_counterexample_conditional_static_contract')
    unknown_cfg=copy.deepcopy(cfg);unknown_cfg['data']['effective']=False
    add('A16',extra,[bad_message,unknown_cfg],'UNKNOWN','effective_contract_unavailable','synthetic_unknown_effective_contract')
    good=copy.deepcopy(bad_message);good['data']['fields']=['sequence','white']
    add('A17',extra,[good,cfg],'REFUTED','requested_message_fields_within_contract','synthetic_matching_message')
    old_cfg=copy.deepcopy(cfg);old_cfg['subject']['session']='old-session'
    add('A18',extra,[bad_message,old_cfg],'UNKNOWN','effective_contract_unavailable','synthetic_other_session_contract')
    partial_msg=copy.deepcopy(good);partial_msg['data'].update(fields=['sequence'],fields_complete=False)
    add('A19',extra,[partial_msg,cfg],'UNKNOWN','partial_field_projection','synthetic_partial_field_projection')
    conflict_cfg=copy.deepcopy(cfg);conflict_cfg['id']='e-conflicting-contract';conflict_cfg['data']['allowed_fields']=['sequence','black']
    add('A20',extra,[bad_message,cfg,conflict_cfg],'UNKNOWN','conflicting_effective_contracts','synthetic_conflicting_effective_contracts')

    tasks, targets = {}, {}
    def task(ident, claims, evidence_rows, expected, provenance):
        tasks[ident]={'claims':copy.deepcopy(claims),'raw_evidence':copy.deepcopy(evidence_rows)}
        targets[ident]=[{'status':s,'reason':r} for s,r in expected]
        origins.append({'id':ident,'source_kind':provenance})
    task('B01',[claim(base,'source_absent'),gap],[src],
         [('REFUTED','positive_event_witness'),('REFUTED','complete_adjacent_gap')],'historical_source_two_claims')
    task('B02',[claim(base,'source_absent'),gap,received],[src,ws],
         [('REFUTED','positive_event_witness'),('REFUTED','complete_adjacent_gap'),('SUPPORTED','positive_event_witness')],'historical_source_and_ws')
    for bid,aid in [('B03','A15'),('B04','A16'),('B05','A20')]:
        task(bid,[public[aid]['claim']],public[aid]['evidence'],[(gold[aid]['status'],gold[aid]['reason'])],next(x['source_kind'] for x in origins if x['id']==aid))
    task('B06',[claim(base,'source_absent'),gap],[zero],
         [('SUPPORTED','complete_zero_observation'),('UNKNOWN','fewer_than_two_events')],'synthetic_zero_source')
    task('B07',[absent,gap],[projected],
         [('UNKNOWN','coverage_not_complete'),('UNKNOWN','coverage_not_complete')],'projected_history_without_complete_coverage')
    sub_gap=copy.deepcopy(gap);sub_gap['window']={'start':14,'end':18}
    task('B08',[absent,sub_gap],[src],
         [('REFUTED','positive_event_witness'),('REFUTED','complete_adjacent_gap')],'historical_narrow_window_requires_exact_aggregate')
    task('B09',[claim(base,'source_absent')],[wrong],[('UNKNOWN','no_matching_observation')],'synthetic_wrong_object')
    task('B10',[received,claim(base,'source_absent')],[no_ws,src],
         [('UNKNOWN','coverage_not_complete'),('REFUTED','positive_event_witness')],'synthetic_missing_ws_with_source_activity')
    for bid,n in [('B11',20),('B12',1000)]:
        regular=copy.deepcopy(src);regular['window']={'start':0.,'end':10.};regular['data']['times']=[(i+.5)*10/n for i in range(n)]
        absent_regular=claim(regular,'source_absent');gap_regular=claim(regular,'source_gap_gt',threshold=2.)
        task(bid,[absent_regular,gap_regular],[regular],
             [('REFUTED','positive_event_witness'),('REFUTED','complete_adjacent_gap')],'synthetic_regular_source_for_payload_scaling')
    write(ROOT/'fixtures/claims_public.json',public)
    write(ROOT/'fixtures/claims_gold.json',gold)
    write(ROOT/'fixtures/selection_public.json',tasks)
    write(ROOT/'fixtures/selection_gold.json',targets)
    write(ROOT/'fixtures/provenance.json',{'original_file':str(OLD/'fixtures/cases.json'),
          'original_sha256':hashlib.sha256((OLD/'fixtures/cases.json').read_bytes()).hexdigest(),
          'origins':origins,'note':'Coverage attestations are controlled-harness assumptions or explicitly synthetic; not LLM-produced completeness claims.'})
    print(json.dumps({'A_cases':len(public),'B_tasks':len(tasks),'network_requests':0}))


if __name__=='__main__':main()
