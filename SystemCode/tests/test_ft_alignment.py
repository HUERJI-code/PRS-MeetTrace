"""Original offline unequal-ASR/stable-reference and tamper tests; no model or AMI."""
from types import SimpleNamespace as NS
import pytest
from meettrace_data.io import DataError
from meettrace_ft_alignment.diagnostics import (reference_tokens, pair_scopes,
    reference_coverage, source_deviations, timing_rows)
from meettrace_ft_alignment.prediction import check_summary, compare_asr, exact_control
from meettrace_ft_alignment.protocol import verify_files, MEETINGS


def word(text, index=0, start=None, end=None):
    return NS(text=text, word_id=f'w{index}', alignment_status='failed' if start is None else 'aligned',
              start_sec=start, end_sec=end, model_dump=lambda: {'text':text})


def event(text,index,start):
    return {'text':text,'agent':'S','source_index':index,'time':{'start_sec':start,'end_sec':start+.1}}


def test_multitoken_repeated_reference_and_empty_source_keep_stable_keys():
    tokens=reference_tokens([event('echo-echo',0,.2),event('echo',1,2.2)])
    assert [t['key'] for t in tokens]==[('S',0,0),('S',0,1),('S',1,0)]
    item=NS(recognition=NS(words=[word('echo-echo'),word('echo',1)]),chunks=[
        {'start_sample':0,'end_sample':16000,'text':'echo-echo'},
        {'start_sample':16000,'end_sample':32000,'text':''},
        {'start_sample':32000,'end_sample':48000,'text':'echo'}])
    pairs=pair_scopes(item,tokens)
    assert [p['source_index'] for p in pairs['native_local']]==[0,0,2]
    assert [p['key'] for p in pairs['global']]==[p['key'] for p in pairs['native_local']]


def test_reference_coverage_unequal_asr_ids_and_raw_candidate_selection():
    pairs=[{'key':('S',0,0),'word_index':0,'start_sec':1.,'end_sec':1.2},
           {'key':('S',1,0),'word_index':1,'start_sec':2.,'end_sec':2.2}]
    timeline=NS(words=[word('one',0,1.,1.2),word('two',1)])
    details=[{'candidate_start_sec':1.,'candidate_end_sec':1.2},
             {'candidate_start_sec':4.,'candidate_end_sec':4.2}]
    raw=timing_rows(pairs,timeline,details,False);candidate=timing_rows(pairs,timeline,details,True)
    assert len(raw)==2 and len(candidate)==1 and raw[1]['difference']==pytest.approx(2)
    new=[{**candidate[0],'word_index':7,'start':1.1,'end':1.3},
         {**raw[1],'key':('S',2,0),'word_index':9}]
    report=reference_coverage(candidate,new)
    assert report['common_reference_paired_candidate_tokens']==1
    assert report['new_reference_paired_candidate_tokens']==1
    assert report['common'][0]['ft_word_index']==7


def test_source_gap_includes_empty_middle_window_and_raw_failure():
    item=NS(chunks=[{'start_sample':0,'end_sample':16000,'text':'alpha'},
                    {'start_sample':16000,'end_sample':32000,'text':''},
                    {'start_sample':32000,'end_sample':48000,'text':'beta gamma'}])
    timeline=NS(words=[word('alpha',0,.2,.3),word('beta',1,35.,35.1),word('gamma',2)])
    result=source_deviations(item,timeline,[{'i':0},{'i':1},{'i':2}])
    assert result['count']==1 and result['all_cases'][0]['source_index']==2
    assert result['all_cases'][0]['raw']=={'i':1}
    assert result['bins_le_point1_point1_to1_1to5_5to30_gt30']==[0,0,0,0,1]


@pytest.mark.parametrize('mutation',['reference','partial','freeze','order'])
def test_publication_barrier_rejects_reference_partial_mixed_freeze(mutation):
    summary={'freeze':{'head':'x'},'all_predictions_published':True,
             'reference_body_accessed':False,'meetings':[{'meeting_id':m} for m in MEETINGS]}
    if mutation=='reference':summary['reference_body_accessed']=True
    if mutation=='partial':summary['all_predictions_published']=False
    if mutation=='freeze':summary['freeze']={'head':'y'}
    if mutation=='order':summary['meetings'].reverse()
    with pytest.raises(DataError):check_summary(summary,{'head':'x'},MEETINGS)


def test_checkpoint_or_source_file_tamper_and_missing_rejected(tmp_path):
    from meettrace_data.io import digest
    p=tmp_path/'tensor';p.write_bytes(b'original-safe-tensor')
    expected={'tensor':digest(p)};verify_files(tmp_path,expected)
    p.write_bytes(b'changed')
    with pytest.raises(DataError):verify_files(tmp_path,expected)
    p.unlink()
    with pytest.raises(DataError):verify_files(tmp_path,expected)


def test_raw_generation_control_is_semantic_and_does_not_ignore_tokens():
    old={k:1 for k in ('samples','duration_sec','audio_sha256','config_sha256','model_version','model_revision','weights_sha256')}
    old.update(text='alpha',chunks=[{'text':'alpha','generation':{'raw_token_ids':[1,2]}}])
    new={**old,'inference_seconds':100.}
    compare_asr(new,old)
    new={**new,'chunks':[{'text':'alpha','generation':{'raw_token_ids':[1,3]}}]}
    with pytest.raises(DataError):compare_asr(new,old)


def test_exact_control_rejects_character_or_resource_drift():
    t=NS(words=['a'],model_version='native',meeting_id='synthetic',duration_sec=3.,transcript_revision=1)
    d={'words':[{'characters':[{'peak':.9}]}],'ctc':{'states':3,'best_path_log_score':-1}}
    exact_control(t,d,t,d)
    for changed in ({**d,'ctc':{'states':4,'best_path_log_score':-1}},
                    {**d,'words':[{'characters':[{'peak':.8}]}]}):
        with pytest.raises(DataError):exact_control(t,changed,t,d)


@pytest.mark.parametrize('cancel',[False,True])
def test_actual_asr_pipeline_publishes_all_or_no_success(tmp_path,monkeypatch,cancel):
    import json,threading,time,wave
    import numpy as np
    from meettrace_ft_alignment import prediction as p
    from meettrace_backend.pipeline.contracts import Context,Cancelled,Recording,Recognition,RecognizedWord
    from meettrace_alignment.dev import BoundInput
    from meettrace_data.io import digest
    out=tmp_path/'out';out.mkdir();epoch=tmp_path/'epoch';epoch.mkdir()
    monkeypatch.setattr(p,'REPOSITORY',tmp_path);monkeypatch.setattr(p,'EPOCH','epoch')
    monkeypatch.setattr(p,'validate',lambda context:({'binding':True},{}))
    monkeypatch.setattr(p,'frozen_tree',lambda:{'head':'frozen'})
    monkeypatch.setattr(p.importlib.metadata,'version',lambda name:{'torch':'2.10.0+cu128','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4'}[name])
    stop=threading.Event();context=Context(stop,time.monotonic()+60);bound=[];predictions={}
    for mid in MEETINGS:
        path=tmp_path/(mid+'.wav')
        with wave.open(str(path),'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE',''));wav.writeframes(np.arange(1600,dtype=np.int16).tobytes())
        rec=Recording(meeting_id=mid,duration_sec=.1,normalized_path=path,normalized_sha256=digest(path),normalized_samples=1600)
        hyp=Recognition(meeting_id=mid,duration_sec=.1,model_version='old-native',words=[RecognizedWord(word_id='asr-000000',text='A')])
        chunks=[{'start_sample':0,'end_sample':1600,'text':'A A','generation':{'raw_token_ids':[1,2,1]}}]
        bound.append(BoundInput(rec,hyp,tuple(chunks)))
        result={'audio_sha256':digest(path),'samples':1600,'duration_sec':.1,'model_version':p.MODEL_VERSION,'text':'A A','chunks':chunks}
        predictions[path]=result;(epoch/(mid+'.prediction.json')).write_text(json.dumps(result),encoding='utf8')
    monkeypatch.setattr(p,'bind_native',lambda context:(bound,{}))
    cuda=NS(empty_cache=lambda:None,get_device_name=lambda _: 'synthetic-device',max_memory_allocated=lambda _:100,max_memory_reserved=lambda _:200)
    torch=NS(cuda=cuda,are_deterministic_algorithms_enabled=lambda:True,
             backends=NS(cuda=NS(matmul=NS(allow_tf32=False)),cudnn=NS(allow_tf32=False)),version=NS(cuda='synthetic'))
    calls=[]
    class Runtime:
        def __init__(self,*args):
            self.torch=torch;self.model_version=p.MODEL_VERSION
            self.loading_info={k:[] for k in ('unexpected_keys','missing_keys','mismatched_keys','error_msgs')}
            self.model=NS(parameters=lambda:iter([NS(dtype='torch.float16',device='cuda:0')]),
                config=NS(_attn_implementation='eager',use_cache=True),training=False,
                generation_config=NS(to_dict=lambda:{}))
        def infer(self,path,ctx,progress):
            calls.append(path);progress(1,1)
            if cancel and len(calls)==2:stop.set()
            return predictions[path]
    if cancel:
        with pytest.raises(Cancelled):p.asr(out,context,Runtime)
        assert not (out/'asr-summary.json').exists()
        assert len(list(out.glob('*.prediction.json')))==1
    else:
        p.asr(out,context,Runtime)
        summary=json.loads((out/'asr-summary.json').read_text())
        assert len(calls)==4 and len(list(out.glob('*.prediction.json')))==4
        assert summary['reference_body_accessed'] is False
        assert [r['words'] for r in summary['meetings']]==[2]*4


def test_fresh_global_pipeline_unequal_targets_and_rehashed_gate_tamper(tmp_path,monkeypatch):
    import json,threading,time,wave
    import numpy as np
    from meettrace_ft_alignment import prediction as p
    from meettrace_backend.pipeline.contracts import Context,Recording,Recognition,RecognizedWord
    from meettrace_alignment.dev import BoundInput
    from meettrace_alignment.runtime import CtcAlignmentService
    from meettrace_alignment.window_experiment import FixedEmissions,save_emissions
    from meettrace_alignment.cli import speech_for
    from meettrace_data.io import digest,write_json
    from meettrace_robust_alignment import runtime as rt,cli,config
    out=tmp_path/'out';out.mkdir();baseline=tmp_path/'baseline';baseline.mkdir()
    asr=tmp_path/'asr';asr.mkdir();write_json(asr/'asr-summary.json',{'synthetic':True})
    path=tmp_path/'original.wav'
    with wave.open(str(path),'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE',''));wav.writeframes(np.arange(1600,dtype=np.int16).tobytes())
    rec=Recording(meeting_id=MEETINGS[0],duration_sec=.1,normalized_path=path,normalized_sha256=digest(path),normalized_samples=1600)
    def item(text,version):
        hyp=Recognition(meeting_id=MEETINGS[0],duration_sec=.1,model_version=version,
            words=[RecognizedWord(word_id=f'asr-{i:06d}',text=t) for i,t in enumerate(text.split())])
        return BoundInput(rec,hyp,({'start_sample':0,'end_sample':1600,'text':text},))
    native=item('A','native');ft=item('A A',p.MODEL_VERSION);vocab={'<pad>':0,'A':1,'|':2}
    probs=np.full((4,3),.005,dtype=np.float32);probs[np.arange(4),[1,0,1,0]]=.99;pvals=np.log(probs)
    centers=199.5+320*np.arange(4);meta={'windows':[],'acoustic_seconds':.01,'cuda_peak_allocated_bytes':0,'cuda_peak_reserved_bytes':0}
    context=Context(threading.Event(),time.monotonic()+60)
    service=CtcAlignmentService(FixedEmissions(vocab,pvals,centers,meta),'native')
    timeline,diagnostic=service.align(rec,speech_for(rec),native.recognition,1,context)
    mid=MEETINGS[0];write_json(baseline/(mid+'.words.json'),timeline.model_dump());write_json(baseline/(mid+'.diagnostics.json'),diagnostic)
    save_emissions(baseline/(mid+'.global-emissions.npz'),pvals,centers);write_json(tmp_path/'vocab.json',vocab)
    monkeypatch.setattr(p,'REPOSITORY',tmp_path);monkeypatch.setattr(p,'BASELINE','baseline')
    monkeypatch.setattr(p,'validate',lambda ctx:None);monkeypatch.setattr(p,'frozen_tree',lambda:{'head':'synthetic'})
    monkeypatch.setattr(p,'identity',lambda:'f'*64)
    monkeypatch.setattr(p,'bind_native',lambda ctx:([native],{}));monkeypatch.setattr(p,'load_asr',lambda *args:{mid:ft})
    calls=[]
    class Runtime:
        def __init__(self,ctx):
            self.vocab=vocab;self.torch=NS(cuda=NS(empty_cache=lambda:None),
                are_deterministic_algorithms_enabled=lambda:True,
                backends=NS(cuda=NS(matmul=NS(allow_tf32=False)),cudnn=NS(allow_tf32=False)))
        def emissions(self,*args):calls.append(args);return pvals.copy(),centers.copy(),meta.copy()
    env={'parameter_dtype':'torch.float32','parameter_device':'cuda:0','attention_implementation':'eager',
         'model_training':False,'loading_info':{k:[] for k in ('unexpected_keys','missing_keys','mismatched_keys','error_msgs')},
         'versions':{'torch':'2.10.0+cu128','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4'}}
    monkeypatch.setattr(rt,'Runtime',Runtime);monkeypatch.setattr(cli,'environment',lambda runtime:env.copy())
    monkeypatch.setattr(config,'model_path',lambda:tmp_path)
    p.alignment(asr,out,context,MEETINGS[:1])
    summary,outputs=p.load_alignment(out,[native],{mid:ft},context,{'head':'synthetic'},MEETINGS[:1],asr)
    assert len(calls)==1 and len(outputs[(mid,'native')][1].words)==1 and len(outputs[(mid,'ft')][1].words)==2
    # Rewrite the diagnostic hash too: the actual CTC/control must still reject it.
    name=out/(mid+'.ft.diagnostics.json');value=json.loads(name.read_text());value['words'][0]['characters'][0]['peak_posterior']=.8
    name.unlink();write_json(name,value)
    summary['meetings'][0]['arms']['ft']['diagnostics_file_sha256']=digest(name)
    summary['meetings'][0]['arms']['ft']['statistics']=p.statistics(outputs[(mid,'ft')][1],value)
    name=out/'alignment-summary.json';name.unlink();write_json(name,summary)
    with pytest.raises(DataError,match='path/characters/gates/resources'):
        p.load_alignment(out,[native],{mid:ft},context,{'head':'synthetic'},MEETINGS[:1],asr)


def test_touching_both_source_boundaries_is_disjoint_even_at_zero_gap():
    item=NS(chunks=[{'start_sample':0,'end_sample':16000,'text':''},
        {'start_sample':16000,'end_sample':32000,'text':'left right'},
        {'start_sample':32000,'end_sample':48000,'text':''}])
    timeline=NS(words=[word('left',0,.8,1.),word('right',1,2.,2.1)])
    result=source_deviations(item,timeline,[{},{}])
    assert result['count']==2 and result['max_gap']==0
    assert result['bins_le_point1_point1_to1_1to5_5to30_gt30']==[2,0,0,0,0]


def test_reference_coverage_percentiles_pool_actual_tokens_across_meetings():
    def row(mid,index,difference):
        return {'key':(mid,'S',index,0),'word_index':(mid,index),'start':difference,'end':difference+.1,
                'difference':difference,'overlap':False,'zero_reference':False}
    old=[row('one',0,10)]+[row('two',i,0) for i in range(9)]
    new=[row('one',0,9)]+[row('two',i,0) for i in range(8)]+[row('two',10,5)]
    report=reference_coverage(old,new)
    assert report['common_reference_paired_candidate_tokens']==9
    assert report['common_native_time_consistency']['median']==0
    assert report['same_reference_midpoint_change']['median']==0
    assert report['lost_reference_coverage_native_time_consistency']['count']==1
    assert report['new_reference_coverage_ft_time_consistency']['median']==5
    with pytest.raises(DataError,match='unique'):reference_coverage(old+old[:1],new)


@pytest.mark.parametrize('cancel',[False,True])
def test_actual_diagnose_pipeline_barrier_complete_manifest_and_cancellation(tmp_path,monkeypatch,cancel):
    import json,threading,time,wave
    import numpy as np
    from meettrace_ft_alignment import diagnostics as d
    from meettrace_backend.pipeline.contracts import Context,Cancelled,Recording,Recognition,RecognizedWord
    from meettrace_alignment.dev import BoundInput
    from meettrace_alignment_audit.evidence import greedy_words
    from meettrace_alignment.window_experiment import save_emissions
    from meettrace_contracts import Word,WordTimeline
    from meettrace_data.io import digest,write_json
    from meettrace_asr.config import canonical_hash
    from meettrace_robust_alignment import config
    out=tmp_path/'out';out.mkdir();asr=tmp_path/'asr';asr.mkdir();smoke=tmp_path/'smoke';smoke.mkdir();full=tmp_path/'full';full.mkdir()
    for path,name in [(asr,'asr-summary.json'),(smoke,'alignment-summary.json'),(full,'alignment-summary.json')]:write_json(path/name,{'synthetic':True})
    ref={'speakers':[{'agent':'S','words':[{'text':'A','lexical':True,'time':{'start_sec':.15,'end_sec':.17}}]}]}
    vocab={'<pad>':0,'A':1,'|':2};write_json(tmp_path/'vocab.json',vocab)
    probs=np.full((9,3),.005,dtype=np.float32);probs[:,1]=.99;probs=np.log(probs);centers=199.5+320*np.arange(9)
    greedy,_=greedy_words(probs,centers,vocab)
    olddir=tmp_path/'Dataset/runs/alignment/robust-libri-diagnostic-v1';olddir.mkdir(parents=True)
    cases=[];bound=[];outputs={};ft={};bindings=[]
    for mid in MEETINGS:
        path=tmp_path/(mid+'.wav')
        with wave.open(str(path),'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE',''));wav.writeframes(np.arange(3200,dtype=np.int16).tobytes())
        rec=Recording(meeting_id=mid,duration_sec=.2,normalized_path=path,normalized_sha256=digest(path),normalized_samples=3200)
        for arm,texts in [('native',['A','']),('ft',['A','A'])]:
            words=[RecognizedWord(word_id=f'asr-{i:06d}',text='A') for i in range(sum(bool(t) for t in texts))]
            hyp=Recognition(meeting_id=mid,duration_sec=.2,model_version=arm,words=words)
            item=BoundInput(rec,hyp,tuple({'start_sample':i*1600,'end_sample':(i+1)*1600,'text':t} for i,t in enumerate(texts)))
            public=[Word(word_id=w.word_id,text=w.text,alignment_status='aligned',start_sec=.15,end_sec=.17) for w in words]
            timeline=WordTimeline(meeting_id=mid,duration_sec=.2,model_version=arm,alignment_version='synthetic',transcript_revision=1,words=public)
            details=[{'word_id':w.word_id,'text':w.text,'normalized':'A','reasons':[],'candidate_start_sec':.15,'candidate_end_sec':.17,
                      'characters':[{'geometric_posterior':.99,'peak_posterior':.99,'occupied_frames':1}]} for w in words]
            outputs[(mid,arm)]=(item,timeline,{'words':details})
            if arm=='native':bound.append(item)
            else:ft[mid]=item
        bindings.append({'reference_canonical_sha256_expected_metadata_only':canonical_hash(ref)})
        cases.append({'meeting_id':mid,'word_id':'asr-000000','source_index':0})
        save_emissions((smoke if mid==MEETINGS[0] else full)/(mid+'.global-emissions.npz'),probs,centers)
        write_json(olddir/(mid+'.robust.greedy.json'),greedy)
    casepath=tmp_path/'meettrace_source_alignment';casepath.mkdir();write_json(casepath/'outlier-cases.json',{'cases':cases})
    monkeypatch.setattr(d,'ROOT',tmp_path/'pkg');monkeypatch.setattr(d,'REPOSITORY',tmp_path)
    monkeypatch.setattr(config,'model_path',lambda:tmp_path)
    monkeypatch.setattr(d,'validate',lambda ctx:ctx.check());monkeypatch.setattr(d,'frozen_tree',lambda:{'head':'synthetic'})
    monkeypatch.setattr(d,'bind_native',lambda ctx:(bound,{'meetings':bindings}))
    events=[]
    def load_asr(*args):events.append('asr');return ft
    def load_alignment(path,*args):
        events.append('smoke' if path==smoke else 'full')
        summary={'asr_summary_sha256':digest(asr/'asr-summary.json'),'smoke_summary_sha256':digest(smoke/'alignment-summary.json')}
        mids=MEETINGS[:1] if path==smoke else MEETINGS[1:]
        return summary,{key:value for key,value in outputs.items() if key[0] in mids}
    monkeypatch.setattr(d,'load_asr',load_asr);monkeypatch.setattr(d,'load_alignment',load_alignment)
    stop=threading.Event();ctx=Context(stop,time.monotonic()+60)
    class Data:
        def __init__(self,*args):pass
        def reference(self,mid):
            assert events[:3]==['asr','smoke','full'];events.append('reference')
            if cancel and mid==MEETINGS[1]:stop.set()
            return ref
    monkeypatch.setattr(d,'SharedDataset',Data)
    # Fixture counts differ from the immutable real-corpus control; all computation remains real.
    monkeypatch.setattr(d,'check_score_controls',lambda corpus,greedy:None)
    if cancel:
        with pytest.raises(Cancelled):d.diagnose(asr,smoke,full,out,ctx)
        assert not (out/'diagnostic-summary.json').exists()
    else:
        d.diagnose(asr,smoke,full,out,ctx)
        summary=json.loads((out/'diagnostic-summary.json').read_text())
        assert summary['corpus_wer']['native']['reference_words']==4
        assert summary['pooled_reference_coverage']['global']['common_reference_paired_candidate_tokens']==4
        manifest=summary['artifact_files_sha256']
        assert any(name.endswith('.wav') for name in manifest) and any(name.endswith('.html') for name in manifest)
        assert set(manifest)=={p.name for p in out.iterdir() if p.name!='diagnostic-summary.json'}
        assert all(digest(out/name)==sha for name,sha in manifest.items())
