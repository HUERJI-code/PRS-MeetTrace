"""Original PCM/CTC execution and publication barriers; no model, GPU or AMI."""
import copy
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace as NS
import wave
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'experiments'))
from meettrace_source_alignment import config,binding,prediction as pred,cli,diagnostics as diag,audit
from meettrace_robust_alignment.config import identity as old_identity
from meettrace_alignment.window_experiment import source_groups
from meettrace_backend.pipeline.contracts import Context,Cancelled,Recording,Recognition,RecognizedWord
from meettrace_data.io import digest,write_json,DataError

def context():return Context(threading.Event(),time.monotonic()+60)

class Runtime:
    vocab={'<pad>':0,'|':1,'A':2}
    def __init__(self):self.calls=[]
    def emissions(self,path,samples,ctx):
        ctx.check();self.calls.append((path,samples));n=max(0,(samples-400)//320+1)
        p=np.full((n,3),.01,dtype=np.float32);p[:,0]=.98
        for i,label in enumerate([2,1,2]):
            if i*2<n:p[i*2]=.01;p[i*2,label]=.98
        return np.log(p),199.5+np.arange(n)*320,{'windows':[{'actual_frames':n}] if n else [],
            'cuda_peak_allocated_bytes':0,'cuda_peak_reserved_bytes':0,'acoustic_seconds':0.}

def fixture(tmp_path):
    path=tmp_path/'original.wav';sizes=[3200,3200,3200,399];raw=np.arange(sum(sizes),dtype=np.int16).tobytes()
    with wave.open(str(path),'wb') as w:w.setparams((1,2,16000,0,'NONE',''));w.writeframes(raw)
    rec=Recording(meeting_id='m',duration_sec=sum(sizes)/16000,normalized_path=path,normalized_sha256=digest(path),normalized_samples=sum(sizes))
    words=[RecognizedWord(word_id=f'w-{i}',text=text) for i,text in enumerate(['A','A','B2','A'])]
    hyp=Recognition(meeting_id='m',duration_sec=rec.duration_sec,model_version='asr-frozen',words=words)
    chunks=[];start=0
    for size,text in zip(sizes,['A A','','B2','A'],strict=True):chunks.append({'start_sample':start,'end_sample':start+size,'text':text});start+=size
    item=NS(recording=rec,recognition=hyp,chunks=chunks);source={'m':{'groups':list(source_groups(item))}}
    # Baseline only needs unchanged identities and public failure states.
    from meettrace_contracts import Word,WordTimeline
    base=WordTimeline(meeting_id='m',duration_sec=rec.duration_sec,model_version=hyp.model_version,alignment_version='old',transcript_revision=1,
        words=[Word(word_id=w.word_id,text=w.text,alignment_status='failed',start_sec=None,end_sec=None) for w in words])
    baseline={'m':(base,{})};cases=[{'meeting_id':'m','word_id':w.word_id,'source_index':j} for j,(_,_,ws) in enumerate(source['m']['groups']) for w in ws]
    return item,source,baseline,cases

def test_real_source_prediction_and_full_join_multiwindow_empty_oov_short(tmp_path):
    item,source,baseline,cases=fixture(tmp_path);out=tmp_path/'full';out.mkdir();runtime=Runtime()
    result=pred.execute(runtime,[item],source,cases,baseline,{},out,context(),'full')
    assert len(runtime.calls)==4 and [s for _,s in runtime.calls]==[3200,3200,3200,399]
    assert len(result['windows'])==4 and result['meetings'][0]['recognition_words']==4
    assert result['meetings'][0]['aligned_candidate_words']==2
    joined=json.loads((out/'m.words.json').read_text());details=json.loads((out/'m.diagnostics.json').read_text())
    assert [(w['word_id'],w['text']) for w in joined['words']]==[(w.word_id,w.text) for w in item.recognition.words]
    assert [w['alignment_status'] for w in joined['words']]==['aligned','aligned','failed','failed']
    assert all(w['start_sec'] is None and w['end_sec'] is None for w in joined['words'][2:])
    assert details['words'][3]['candidate_start_sec'] is None
    assert json.loads((out/'m.source-001.diagnostics.json').read_text())['cached_emission_frames']==9
    assert details['alignment_seconds']>=0 and result['meetings'][0]['source_disjoint']==0
    binding_value={'binding':'frozen'}
    summary={**result,**binding_value,'phase':'full','working_tree_dirty':False,'reference_body_accessed':False,
        'all_predictions_published':True,'fixed_summary_file_sha256':'fixed-sha'}
    write_json(out/'full-summary.json',summary)
    _,windows,full=pred.load_run(out,'full',[item],source,cases,baseline,{},binding_value,context(),'fixed-sha')
    assert len(windows)==4 and full['m'][0].model_dump()==joined

def test_source_offset_is_exact_and_no_full_recognition_replaced(tmp_path):
    item,source,_,_=fixture(tmp_path);out=tmp_path/'out';out.mkdir()
    # Same valid A target at nonzero source offset; source 1 was empty.
    words=[RecognizedWord(word_id='original-nonzero',text='A')];item.chunks[1]['text']='A'
    item.recognition=item.recognition.model_copy(update={'words':item.recognition.words[:2]+words+item.recognition.words[2:]})
    source['m']['groups'][1]=(3200,6400,words)
    before=item.recognition.model_dump()
    timeline,d=pred.source_prediction(Runtime(),item,1,source['m'],out,context())
    assert len(timeline.words)==1 and timeline.words[0].word_id=='original-nonzero'
    assert timeline.words[0].start_sec==.2+39.5/16000
    assert d['words'][0]['candidate_start_sec']==timeline.words[0].start_sec
    assert timeline.duration_sec==item.recording.duration_sec and item.recognition.model_dump()==before

@pytest.mark.parametrize('changed',['word','char','ctc'])
def test_old_source_control_rejects_independent_tamper(tmp_path,changed):
    item,source,baseline,cases=fixture(tmp_path);old_path=tmp_path/'old';old_path.mkdir()
    control=pred.source_prediction(Runtime(),item,0,source['m'],old_path,context());bad=copy.deepcopy(control)
    if changed=='word':bad[0].words[0]=bad[0].words[0].model_copy(update={'start_sec':.001})
    elif changed=='char':bad[1]['words'][0]['characters'][0]['peak_posterior']=.123
    else:bad[1]['ctc']['best_path_log_score']-=1
    out=tmp_path/'new';out.mkdir()
    with pytest.raises(DataError,match='control differs'):pred.execute(Runtime(),[item],source,cases,baseline,{('m',0):bad},out,context(),'fixed')

@pytest.mark.parametrize('changed',['selected','duplicate','emissions','binding','partial'])
def test_fixed_publication_tamper_rejected(tmp_path,changed):
    item,source,baseline,cases=fixture(tmp_path);out=tmp_path/'fixed';out.mkdir()
    result=pred.execute(Runtime(),[item],source,cases,baseline,{},out,context(),'fixed');b={'binding':'same'}
    summary={**result,**b,'phase':'fixed','working_tree_dirty':False,'reference_body_accessed':False,'all_predictions_published':True,'fixed_summary_file_sha256':None}
    if changed=='selected':summary['selected_cases'][0]['robust_source']['start_sec']=.05
    elif changed=='duplicate':summary['windows'].append(summary['windows'][0])
    elif changed=='emissions':(out/'m.source-000.emissions.npz').write_bytes(b'changed')
    elif changed=='binding':summary['binding']='different'
    else:summary['all_predictions_published']=False
    write_json(out/'fixed-summary.json',summary)
    with pytest.raises(DataError):pred.load_run(out,'fixed',[item],source,cases,baseline,{},b,context())

def test_cancel_has_no_success_publication(tmp_path,monkeypatch):
    monkeypatch.setattr(cli,'dataset_path',lambda _:tmp_path/'out')
    def cancelled(_):raise Cancelled()
    monkeypatch.setattr(cli,'inputs',cancelled)
    assert cli.main(['fixed','--output','out'])==130
    assert not (tmp_path/'out/fixed-summary.json').exists()
    assert json.loads((tmp_path/'out/failure.json').read_text())['status']=='cancelled'

def test_full_rejects_before_runtime(tmp_path,monkeypatch):
    monkeypatch.setattr(cli,'dataset_path',lambda p:tmp_path/p)
    monkeypatch.setattr(cli,'inputs',lambda _:([NS()],{}, {}, [],[],[],{},{}))
    monkeypatch.setattr(cli,'Runtime',lambda _:pytest.fail('runtime must not load'))
    def reject(*a,**k):raise DataError('incomplete fixed')
    monkeypatch.setattr(cli,'load_run',reject)
    assert cli.main(['full','--fixed','missing','--output','out'])==1
    assert not (tmp_path/'out/full-summary.json').exists()

@pytest.mark.parametrize('phase',['fixed','full'])
def test_reference_after_publication_barrier_only(tmp_path,monkeypatch,phase):
    monkeypatch.setattr(diag,'inputs',lambda _:([NS()],{}, {}, [],[],[],{},{}))
    monkeypatch.setattr(diag,'SharedDataset',lambda *_:pytest.fail('reference access before complete predictions'))
    def load(*a,**k):
        if a[1]==phase:raise DataError('partial publication')
        return {},{},{}
    monkeypatch.setattr(diag,'load_run',load);monkeypatch.setattr(diag,'digest',lambda _:'fixed-sha')
    with pytest.raises(DataError):diag.diagnose(tmp_path,tmp_path,tmp_path,context())

def test_case_union_dedup_and_source_conflict(tmp_path):
    item,_,_,cases=fixture(tmp_path)
    assert binding.union_cases(cases,[cases[0]],[item])==cases
    with pytest.raises(DataError):binding.union_cases(cases,[{**cases[0],'source_index':1}],[item])
    with pytest.raises(DataError):binding.union_cases([],[{**cases[0],'word_id':'missing'}],[item])

def test_repeat_structure_not_words_or_truth():
    assert audit.repeat(['A','B']*14+['C'])=={'period_words':2,'repeats':14,'covered_words':28,'start_word_offset':0}
    assert audit.repeat(['A','B','C'])['repeats']==0

def test_readonly_audit_rebuilds_raw_chain_and_exact_original_pcm(tmp_path,monkeypatch):
    item,source,baseline,cases=fixture(tmp_path);old=tmp_path/'old';fixed=tmp_path/'fixed';decoded=tmp_path/'decoded'
    for p in (old,fixed,decoded):p.mkdir()
    details=[{'candidate_start_sec':a,'candidate_end_sec':b,'reasons':reasons} for a,b,reasons in
        [(.4,.42,[]),(.45,.5,['low_character_posterior']),(None,None,['unsupported_word']),(.61,.62,[])]]
    d={'words':details};greedy=[{'text':'A','start_sec':.4,'end_sec':.42}]
    write_json(old/'m.diagnostics.json',d);write_json(decoded/'m.robust.greedy.json',greedy)
    ref={'speakers':[{'agent':'synthetic','words':[{'text':'A','lexical':True,'time':{'start_sec':.4,'end_sec':.42}}]}]}
    from meettrace_asr.config import canonical_hash
    write_json(old/'full-summary.json',{'meetings':[{'meeting_id':'m','diagnostics_sha256':canonical_hash(d)}]})
    write_json(fixed/'fixed-summary.json',{'windows':[]})
    write_json(decoded/'diagnostic-summary.json',{'artifact_sha256':{'m.robust.greedy.json':digest(decoded/'m.robust.greedy.json')}})
    native={'meetings':[{'meeting_id':'m','reference_canonical_sha256_expected_metadata_only':canonical_hash(ref)}]}
    monkeypatch.setattr(audit,'inputs',lambda _:([item],native,{'m':{'diagnostics':d}}, {},source,cases))
    def path(value):return fixed if 'fixed-v1' in value else decoded if 'diagnostic-v1' in value else old
    monkeypatch.setattr(audit,'dataset_path',path);monkeypatch.setattr(audit,'SharedDataset',lambda _:NS(reference=lambda _:ref))
    out=tmp_path/'audit';out.mkdir();result=audit.audit([item],baseline,[cases[0]],out,context())
    row=result['safe_evidence']['cases'][0]
    assert result['safe_evidence']['case_count']==1 and row['raw_chain_words']==2 and row['raw_chain_aligned']==1
    assert row['greedy_placement_exact'] and not row['greedy_source_exact']
    assert row['disjoint_distance_seconds']==.2 and len(list(out.glob('*.wav')))==3
    private=json.loads((out/'all19.private-evidence.json').read_text())
    assert len(private[0]['source_all_raw_paths'])==2 and len(private[0]['disjoint_raw_target_chain'])==2
    with wave.open(str(item.recording.normalized_path),'rb') as w:expected=w.readframes(3200)
    with wave.open(str(out/'m.w-0.native-source.wav'),'rb') as w:assert w.readframes(3200)==expected

def test_exact_rf_single_frame_and_cancelled_source(tmp_path):
    item,source,_,_=fixture(tmp_path);out=tmp_path/'out';out.mkdir()
    source['m']['groups'][0]=(0,400,[item.recognition.words[0]])
    # Crop uses frozen native chunk metadata, so a mismatched group must be rejected.
    with pytest.raises(DataError):pred.source_prediction(Runtime(),item,0,source['m'],out,context())
    item.chunks[0].update(end_sample=400,text='A')
    timeline,d=pred.source_prediction(Runtime(),item,0,source['m'],out,context())
    assert d['cached_emission_frames']==1 and timeline.words[0].alignment_status=='aligned'
    assert timeline.words[0].start_sec==39.5/16000 and timeline.words[0].end_sec==359.5/16000
    c=context();c.stop.set()
    with pytest.raises(Cancelled):pred.source_prediction(Runtime(),item,1,source['m'],out,c)

def test_legacy_identity_and_nineteen_metadata_preserved():
    assert old_identity()=='64914c5653847d4662549155ea4f6cc0093a9047b5af2ad581e63926978e0df7'
    rows=json.loads((config.ROOT/'outlier-cases.json').read_text())['cases']
    assert len(rows)==19 and len({(r['meeting_id'],r['source_index']) for r in rows})==14
    assert all(set(r)=={'meeting_id','word_id','source_index'} for r in rows)
    fixed=json.loads((config.ROOT/'fixed-cases.json').read_text())['cases']
    assert len(fixed)==125 and len({(r['meeting_id'],r['source_index']) for r in fixed})==86
    assert {(r['meeting_id'],r['word_id']) for r in rows}<={(r['meeting_id'],r['word_id']) for r in fixed}
    assert config.PROTOCOL['default_change'] is False

def test_missing_exploration_is_not_normal_input_but_formal_summary_is_required(monkeypatch):
    lock=json.loads((config.ROOT/'binding.json').read_text(encoding='utf8'))
    required=lock['previous_summary_file_sha256'];changed=False;seen=[]
    paths={'ctc-robust-libri-comparison.summary.json':required['robust_report'],
        'fixed-summary.json':required['robust_fixed'],'full-summary.json':required['robust_full'],
        'diagnostic-summary.json':required['robust_diagnostic'],'fixed-cases.json':required['original_107_ids'],
        'outlier-cases.json':lock['outlier_cases_file_sha256']}
    def fake_digest(path):
        seen.append(str(path))
        if 'robust-disjoint-initial-readonly' in str(path):raise FileNotFoundError('archived exploration absent')
        if changed and path.name=='full-summary.json':return 'tampered-required-formal-summary'
        return paths[path.name]
    monkeypatch.setattr(binding,'read',lambda _:lock);monkeypatch.setattr(binding,'digest',fake_digest)
    monkeypatch.setattr(binding,'old_sources',lambda:lock['previous_source_sha256'])
    monkeypatch.setattr(binding,'source_hashes',lambda:lock['previous_legacy_source_sha256'])
    monkeypatch.setattr(binding,'old_identity',lambda:lock['previous_experiment_identity_sha256'])
    class NativeReached(Exception):pass
    def normal_native(_):raise NativeReached()
    monkeypatch.setattr(binding,'old_inputs',normal_native)
    with pytest.raises(NativeReached):binding.inputs(context())
    assert not any('robust-disjoint-initial-readonly' in p for p in seen)
    changed=True
    with pytest.raises(DataError,match='historical source/publication'):binding.inputs(context())
