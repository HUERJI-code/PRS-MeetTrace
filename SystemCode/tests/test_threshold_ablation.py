"""Original CPU fixtures exercise actual masks, publication, matching and PCM."""
import copy
import json
import math
import threading
import time
import wave
from pathlib import Path
import numpy as np
import pytest
from meettrace_backend.pipeline.contracts import Context,Cancelled,RecognizedWord
from meettrace_alignment.ctc import candidates
from meettrace_data.io import DataError,write_json
from meettrace_threshold_ablation import protocol as p,gates as g,blind as b,diagnostics as d,evidence as e,cli
REAL_LOAD_INPUT=b.load_input


def context():return Context(threading.Event(),time.monotonic()+60)


def detail(index,text,values,start=.1,end=.3,reasons=()):
    chars=[{'geometric_posterior':geo,'peak_posterior':peak,'occupied_frames':1} for geo,peak in values]
    return {'word_id':f'asr-{index:06d}','text':text,'normalized':text.upper() if values else None,
            'reasons':sorted(set(reasons)|g.score_reasons(chars,.5,.2)),
            'candidate_start_sec':start if values else None,'candidate_end_sec':end if values else None,'characters':chars}


def timeline(details):
    return {'meeting_id':'ES2011a','duration_sec':1.,'model_version':'original-fixture-asr','alignment_version':'old',
            'transcript_revision':1,'contract_version':'1.0.0','result_schema_version':'1.0.0',
            'words':[{'word_id':x['word_id'],'text':x['text'],'alignment_status':'failed' if x['reasons'] else 'aligned',
                      'start_sec':None if x['reasons'] else x['candidate_start_sec'],
                      'end_sec':None if x['reasons'] else x['candidate_end_sec']} for x in details]}


def test_working_single_bad_character_and_redundant_controls():
    values=[(.8,.9)]*4+[(.39425045,.5),(.18002648,.18002648),(.44130084,.5)]
    row=detail(0,'working',values,start=.2,end=.5);original=copy.deepcopy(row);t=timeline([row])
    results={arm['id']:g.project(t,[row],arm,'experiment-'+arm['id']) for arm in p.ARMS}
    assert [arm for arm,(words,mask) in results.items() if mask['mask']==[True]]==['g10-p10']
    for arm,(words,mask) in results.items():
        assert words['words'][0]['start_sec']==(.2 if mask['mask'][0] else None)
        assert words['words'][0]['end_sec']==(.5 if mask['mask'][0] else None)
        assert mask['raw_identity_sha256']==results['g50-p20'][1]['raw_identity_sha256']
    assert row==original and not results['g50-p00'][1]['mask'][0]


@pytest.mark.parametrize('reason',['long_internal_blank','long_word_span','long_character_occupancy','unsupported_word','no_ctc_path','outside_original_duration'])
def test_other_gates_survive_every_relaxation(reason):
    row=detail(0,'hi',[(.15,.18)]*2)
    if reason=='long_internal_blank':row['reasons'].append(reason);row['reasons'].sort()
    if reason=='long_word_span':row['candidate_end_sec']=3.;row['reasons'].append(reason);row['reasons'].sort()
    if reason=='long_character_occupancy':row['characters'][0]['occupied_frames']=26;row['reasons'].append(reason);row['reasons'].sort()
    if reason=='unsupported_word':row=detail(0,'42',[],reasons=[reason])
    if reason=='no_ctc_path':row=detail(0,'hi',[],reasons=[reason]);row['normalized']='HI'
    if reason=='outside_original_duration':row['candidate_end_sec']=row['candidate_start_sec'];row['reasons'].append(reason);row['reasons'].sort()
    t=timeline([row]);t['duration_sec']=4.
    for arm in p.ARMS:
        words,mask=g.project(t,[row],arm,'new');assert mask['mask']==[False] and reason in mask['reasons'][0]
        assert words['words'][0]['start_sec'] is None and words['words'][0]['end_sec'] is None


@pytest.mark.parametrize('mutation',['id','text','chars','nan','geo-peak','unknown','rawnull','count'])
def test_tampered_raw_identity_rejected(mutation):
    row=detail(0,'hi',[(.8,.9)]*2);t=timeline([row])
    if mutation=='id':row['word_id']='mixed-version-id'
    if mutation=='text':row['text']='other'
    if mutation=='chars':row['characters'].pop()
    if mutation=='nan':row['characters'][0]['peak_posterior']=float('nan')
    if mutation=='geo-peak':row['characters'][0]['geometric_posterior']=.99
    if mutation=='unknown':row['reasons']=['invented']
    if mutation=='rawnull':row['candidate_end_sec']=None
    with pytest.raises(DataError):g.project(t,[] if mutation=='count' else [row],p.ARMS[0],'new')


def test_actual_ctc_diagnostics_feed_threshold_projection():
    words=[RecognizedWord(word_id='asr-000000',text='Hi')];vocab={'<pad>':0,'|':1,'H':2,'I':3}
    probs=np.full((8,4),.01,dtype=np.float32);probs[:,0]=.97
    probs[2:4]=[.1,.1,.7,.1];probs[4:6]=[.3,.2,.2,.3]
    rows,ctc=candidates(words,vocab,np.log(probs),199.5+320*np.arange(8),.16,context())
    assert ctc['best_path_log_score']<0 and rows[0]['candidate_start_sec'] is not None
    t=timeline(rows);t['duration_sec']=.16
    masks=[g.project(t,rows,arm,'new')[1]['mask'][0] for arm in p.ARMS]
    assert masks[0] is False and masks[-2] is True and masks[-1] is False


@pytest.fixture
def experiment(tmp_path,monkeypatch):
    root=tmp_path/'repo';root.mkdir();monkeypatch.setattr(p,'REPOSITORY',root);monkeypatch.setattr(p,'MEETINGS',('ES2011a',))
    stamp={'head':'a'*40,'source_sha256':{},'protocol_sha256':'fixture'}
    monkeypatch.setattr(p,'freeze',lambda:copy.deepcopy(stamp));monkeypatch.setattr(p,'validate',lambda ctx:ctx.check())
    monkeypatch.setattr(b,'check_history',lambda ctx:ctx.check())
    rows=[detail(0,'hi',[(.8,.9)]*2,start=.1,end=.2),detail(1,'go',[(.15,.18)]*2,start=.3,end=.4)]
    t=timeline(rows);pred={'text':'hi go','duration_sec':1.,'samples':16000,
                         'chunks':[{'start_sample':0,'end_sample':16000,'text':'hi go'}]}
    diag={'words':rows,'ctc':{'score':-1}}
    monkeypatch.setattr(b,'load_input',lambda mid,ctx:(copy.deepcopy(pred),copy.deepcopy(t),copy.deepcopy(diag),[True,False]))
    monkeypatch.setattr(d,'load_input',b.load_input)
    monkeypatch.setattr(b,'EXPECTED',(2,1,4,0));monkeypatch.setattr(b,'EXPECTED_ANOMALIES',(0,None))
    reference={'meeting_id':'ES2011a','split':'dev','duration_sec':1.,'speakers':[{'agent':'fixture-speaker',
        'words':[{'lexical':True,'text':'hi go','time':{'start_sec':.1,'end_sec':.4}}]}]}
    ref=root/'Dataset/prepared/ami-selected-v1/ES2011a.reference.json';ref.parent.mkdir(parents=True);write_json(ref,reference)
    with wave.open(str(ref.with_name('ES2011a.wav')),'wb') as audio:
        audio.setparams((1,2,16000,0,'NONE',''));audio.writeframes(np.arange(16000,dtype='<i2').tobytes())
    pairs,_=d.scopes(d.reference_tokens(reference),t['words'],pred)
    old=root/'Dataset/runs/ft-alignment/diagnostic-v1';old.mkdir(parents=True)
    write_json(old/'ES2011a.ft.lexical-pairs.json',pairs);write_json(old/'ES2011a.greedy.json',[])
    monkeypatch.setitem(p.PROTOCOL,'mandatory',[('ES2011a','asr-000001')])
    return root,rows,pred,stamp


def test_actual_blind_then_diagnose_pipeline_and_pcm(experiment,tmp_path,monkeypatch):
    root,rows,pred,stamp=experiment;out=tmp_path/'blind';original=p.read
    def barrier(path):
        assert '.reference.json' not in str(path) and 'lexical-pairs' not in str(path)
        return original(path)
    monkeypatch.setattr(p,'read',barrier);b.blind(out,context());b.load_blind(out,context())
    assert (out/'blind-summary.json').exists()
    monkeypatch.setattr(p,'read',original);diagnostics=tmp_path/'diagnose';result=d.diagnose(out,diagnostics,context())
    baseline=result['pooled']['g50-p20/global/candidate'];relaxed=result['pooled']['g10-p10/global/new']
    assert baseline['timing']['token_pairs']==1 and relaxed['timing']['token_pairs']==1
    assert result['pooled']['g10-p10/global/baseline_stable']==result['pooled']['g50-p20/global/baseline_stable']
    assert (diagnostics/'diagnostic-summary.json').exists() and result['reference_only_after_all_blind_masks']
    for name,sha in result['files_sha256'].items():assert p.digest(diagnostics/name,context())==sha
    case=p.read(diagnostics/'fixed-cases.json')[0]
    for clip in case['pcm']:
        with wave.open(str(root/'Dataset/prepared/ami-selected-v1/ES2011a.wav'),'rb') as src,wave.open(str(diagnostics/clip['file']),'rb') as got:
            src.setpos(clip['start_sample']);assert src.readframes(clip['end_sample']-clip['start_sample'])==got.readframes(got.getnframes())


@pytest.mark.parametrize('kind',['mask','rawhash','summary','extra'])
def test_blind_reload_rejects_tamper_even_rehashed(experiment,tmp_path,kind):
    out=tmp_path/'blind';b.blind(out,context());summary=p.read(out/'blind-summary.json')
    name='ES2011a.g10-p10.mask.json';value=p.read(out/name)
    if kind=='mask':value['mask'][0]=False
    if kind=='rawhash':value['raw_identity_sha256']='f'*64
    if kind in ('mask','rawhash'):(out/name).write_text(json.dumps(value));summary['files_sha256'][name]=p.digest(out/name,context())
    if kind=='summary':summary['meetings'][0]['arms'][0]['candidates']=2
    if kind=='extra':(out/'unexpected').write_text('original')
    (out/'blind-summary.json').write_text(json.dumps(summary))
    with pytest.raises(DataError):b.load_blind(out,context())


def test_no_reference_read_before_missing_or_invalid_barrier(experiment,tmp_path,monkeypatch):
    reader=p.read;seen=[]
    def guard(path):seen.append(str(path));assert '.reference.json' not in str(path);return reader(path)
    monkeypatch.setattr(p,'read',guard)
    with pytest.raises(DataError):d.diagnose(tmp_path/'absent',tmp_path/'diagnose',context())
    assert not (tmp_path/'diagnose').exists()


def test_cancellation_before_success_publication_leaves_no_summary(experiment,tmp_path,monkeypatch):
    out=tmp_path/'blind';ctx=context();writer=b.write_json
    def cancel(path,value):
        writer(path,value)
        if str(path).endswith('g10-p10.mask.json'):ctx.stop.set()
    monkeypatch.setattr(b,'write_json',cancel)
    with pytest.raises(Cancelled):b.blind(out,ctx)
    assert not (out/'blind-summary.json').exists()


def test_empty_sources_repeated_events_and_multi_token_reference_keys():
    ref={'speakers':[{'agent':'s','words':[{'text':'go go','lexical':True,'time':{'start_sec':0.,'end_sec':.2}},
                                           {'text':'go','lexical':True,'time':{'start_sec':.5,'end_sec':.6}}]}]}
    tokens=d.reference_tokens(ref);assert len({tuple(t['key']) for t in tokens})==3
    words=[{'text':'go'},{'text':'go'},{'text':'go'}]
    pred={'chunks':[{'text':'','start_sample':0,'end_sample':1},{'text':'go go','start_sample':1,'end_sample':6400},
                    {'text':'go','start_sample':6400,'end_sample':16000}]}
    pairs,_=d.scopes(tokens,words,pred)
    assert [x['source_index'] for x in pairs['native_local']]==[1,1,2]
    assert len({tuple(x['key']) for x in pairs['native_local']})==3


def test_pooling_quantiles_union_and_unknown_are_not_false_acceptance():
    def row(mid,i,error):return {'meeting_id':mid,'word_index':i,'overlap':False,'zero_reference':False,
                                 'start_error':error,'end_error':error,'midpoint_error':error}
    a=[row('a',0,0.)];brows=[row('b',i,10.) for i in range(9)]
    assert d.measures(a+brows)['midpoint_error']['median']==10.
    assert d.measures(a+brows)['distinct_words']==10
    risk=d.risk_counts({'wrong':{0,1},'unknown':{1,2}},set(range(4)))
    assert risk['union_any']==3 and risk['intersection_all']==1 and risk['pairwise_intersections']['wrong/unknown']==1


def test_source_touching_boundary_and_empty_chunk_are_disjoint():
    rows=[detail(0,'hi',[(.8,.9)]*2,start=.3,end=.5),detail(1,'go',[(.8,.9)]*2,start=.7,end=.8)]
    pred={'chunks':[{'text':'','start_sample':0,'end_sample':1600},{'text':'hi','start_sample':8000,'end_sample':9600},
                    {'text':'go','start_sample':9600,'end_sample':11200}]}
    got=g.source_rows(pred,rows,[True,True]);assert [x['source_index'] for x in got]==[1,2] and all(x['gap']==0 for x in got)


def test_case_selection_is_hash_stable_and_mandatory_never_lost(monkeypatch):
    monkeypatch.setitem(p.PROTOCOL,'mandatory',[('fixture','fixed')]);rows=[{'meeting_id':'fixture','word_id':str(i),'layers':['baseline-passed']} for i in range(20)]
    assert d.select_cases(rows)==d.select_cases(list(reversed(rows)))
    selected=d.select_cases(rows);assert len(selected)==4 and any(r['word_id']=='fixed' for r in selected)


@pytest.mark.parametrize('mutation',['none','probability','centers','wordorder','publictime','charflag','members'])
def test_actual_input_loader_checks_emissions_asr_and_public_gates(tmp_path,monkeypatch,mutation):
    rows=[detail(0,'hi',[(.8,.9)]*2)];t=timeline(rows)
    pred={'model_version':t['model_version'],'duration_sec':1.,'samples':16000,'audio_sha256':'a'*64,
          'text':'hi','chunks':[{'text':'hi','start_sample':0,'end_sample':16000}]}
    diag={'words':rows,'audio_sha256':'a'*64,'normalized_samples':16000,'ctc':{'frames':49}}
    paths={k:tmp_path/(k+('.npz' if k=='emissions' else '.json')) for k in ('prediction','timeline','diagnostics','emissions')}
    probs=np.full((49,32),-math.log(32),dtype=np.float32);centers=199.5+320*np.arange(49)
    if mutation=='probability':probs[0,0]=0.
    if mutation=='centers':centers[0]+=1
    if mutation=='wordorder':t['words'][0]['word_id']='asr-000999'
    if mutation=='publictime':t['words'][0]['end_sec']=.9
    if mutation=='charflag':diag['words'][0]['reasons']=['low_character_peak']
    for key,value in (('prediction',pred),('timeline',t),('diagnostics',diag)):write_json(paths[key],value)
    data={'log_probs':probs,'centers':centers}
    if mutation=='members':data['unexpected']=np.zeros(1)
    np.savez(paths['emissions'],**data);monkeypatch.setattr(b,'input_paths',lambda mid:paths)
    if mutation=='none':assert REAL_LOAD_INPUT('ES2011a',context())[3]==[True]
    else:
        with pytest.raises(DataError):REAL_LOAD_INPUT('ES2011a',context())


def test_binding_hashes_reference_bytes_without_parsing_and_rejects_mutation(tmp_path,monkeypatch):
    import hashlib
    root=tmp_path/'repo';root.mkdir();lockdir=tmp_path/'code';lockdir.mkdir();ref=root/'dev.reference.json'
    ref.write_bytes(b'original invalid JSON must remain opaque before barrier')
    write_json(lockdir/'binding.json',{'schema':'meettrace-threshold-binding-v1','historical_freeze':'1da86ae',
                                     'files':{ref.name:hashlib.sha256(ref.read_bytes()).hexdigest()}})
    monkeypatch.setattr(p,'ROOT',lockdir);monkeypatch.setattr(p,'REPOSITORY',root)
    assert p.validate(context())['files']
    ref.write_bytes(b'changed')
    with pytest.raises(DataError):p.validate(context())


def test_diagnose_cancelled_at_final_publication_has_no_success(experiment,tmp_path,monkeypatch):
    out=tmp_path/'blind';b.blind(out,context());ctx=context();writer=d.write_json
    def cancel(path,value):
        writer(path,value)
        if str(path).endswith('all-new-source-disjoint.json'):ctx.stop.set()
    monkeypatch.setattr(d,'write_json',cancel);diagnostic=tmp_path/'diagnose'
    with pytest.raises(Cancelled):d.diagnose(out,diagnostic,ctx)
    assert not (diagnostic/'diagnostic-summary.json').exists()


def test_source_freeze_drift_rejects_blind_final_publication(experiment,tmp_path,monkeypatch):
    out=tmp_path/'blind';writer=b.write_json
    def drift(path,value):
        writer(path,value)
        if str(path).endswith('g10-p10.mask.json'):monkeypatch.setattr(p,'freeze',lambda:{'changed':True})
    monkeypatch.setattr(b,'write_json',drift)
    with pytest.raises(DataError):b.blind(out,context())
    assert not (out/'blind-summary.json').exists()


def test_cli_existing_output_is_not_modified_and_failure_is_not_success(experiment,tmp_path,monkeypatch):
    existing=tmp_path/'existing';existing.mkdir();(existing/'owned').write_text('original fixture')
    monkeypatch.setattr(p,'run_path',lambda value:existing)
    assert cli.main(['blind','--output','existing'])==1
    assert {x.name for x in existing.iterdir()}=={'owned'}
    fresh=tmp_path/'fresh';monkeypatch.setattr(p,'run_path',lambda value:fresh)
    def fail(out,ctx):out.mkdir();raise DataError('original fixture failure')
    monkeypatch.setattr(cli,'blind',fail)
    assert cli.main(['blind','--output','fresh'])==1
    assert p.read(fresh/'failure.json')['success'] is False and not (fresh/'blind-summary.json').exists()


def test_cancel_during_success_file_fsync_never_publishes_manifest(experiment,tmp_path,monkeypatch):
    out=tmp_path/'final';out.mkdir();ctx=context();fsync=p.os.fsync
    def cancel(fd):fsync(fd);ctx.stop.set()
    monkeypatch.setattr(p.os,'fsync',cancel)
    with pytest.raises(Cancelled):p.publish(out,'blind-summary.json',{'success':True},ctx,experiment[3])
    assert list(out.iterdir())==[]


def test_success_budget_includes_exact_summary_bytes(experiment,tmp_path,monkeypatch):
    out=tmp_path/'bounded';out.mkdir();value={'original_fixture':list(range(20))}
    encoded=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    monkeypatch.setitem(p.PROTOCOL,'limits',{**p.PROTOCOL['limits'],'output_bytes':len(encoded)-1})
    with pytest.raises(DataError):p.publish(out,'blind-summary.json',value,context(),experiment[3])
    assert not list(out.iterdir())
    monkeypatch.setitem(p.PROTOCOL,'limits',{**p.PROTOCOL['limits'],'output_bytes':len(encoded)})
    p.publish(out,'blind-summary.json',value,context(),experiment[3])
    assert (out/'blind-summary.json').read_bytes()==encoded


def test_stdout_failure_cannot_add_failure_after_committed_success(experiment,tmp_path,monkeypatch):
    import builtins
    out=tmp_path/'published';monkeypatch.setattr(p,'run_path',lambda value:out)
    def success(path,ctx):path.mkdir();write_json(path/'blind-summary.json',{'committed':True})
    monkeypatch.setattr(cli,'blind',success)
    monkeypatch.setattr(builtins,'print',lambda *a,**k:(_ for _ in ()).throw(BrokenPipeError()))
    assert cli.main(['blind','--output','fresh'])==0
    assert {x.name for x in out.iterdir()}=={'blind-summary.json'}
