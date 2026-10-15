"""Synthetic model/processor/PCM and tamper tests; no Torch, GPU, AMI or downloads."""
import copy
from contextlib import nullcontext
import hashlib
import io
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
from meettrace_robust_alignment import runtime as rt,artifacts as art,prediction as pred,cli,diagnostics as diag,binding,config
from meettrace_alignment.ctc import targets,candidates
from meettrace_backend.pipeline.contracts import Context,Cancelled,Recording,Recognition,RecognizedWord
from meettrace_data.io import digest
from meettrace_contracts import Word,WordTimeline
from meettrace_data.io import DataError


def context():return Context(threading.Event(),time.monotonic()+60)
def vocabulary():return {'<pad>':0,'|':4,'A':8,**{f'x-{i}':i for i in range(32) if i not in (0,4,8)}}
def components():
    cfg=NS(conv_kernel=[10,3,3,3,3,2,2],conv_stride=[5,2,2,2,2,2,2],pad_token_id=0,vocab_size=32,
        feat_extract_norm='layer',do_stable_layer_norm=True,hidden_size=1024,num_hidden_layers=24)
    extractor=NS(return_attention_mask=True,sampling_rate=16000,do_normalize=True,padding_side='right',padding_value=0)
    return cfg,extractor,vocabulary()


@pytest.mark.parametrize('component,key,value',[(0,'feat_extract_norm','group'),(0,'conv_stride',[5,2,2,2,2,2,1]),
    (0,'do_stable_layer_norm',False),(1,'return_attention_mask',False),(1,'do_normalize',False)])
def test_official_geometry_processor_contract(component,key,value):
    cfg,extractor,vocab=components();rt.check_components(cfg,extractor,vocab)
    setattr((cfg,extractor)[component],key,value)
    with pytest.raises(DataError):rt.check_components(cfg,extractor,vocab)


def test_base_token_mapping_not_accepted():
    cfg,extractor,vocab=components();vocab['A']=7
    with pytest.raises(DataError):rt.check_components(cfg,extractor,vocab)


@pytest.mark.parametrize('key',['missing_keys','unexpected_keys','mismatched_keys','error_msgs'])
def test_all_loading_lists_must_exist_and_be_empty(key):
    good={k:[] for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')};rt.check_loading(good)
    bad=copy.deepcopy(good);bad[key]=['a-random-or-unexpected-weight']
    with pytest.raises(DataError):rt.check_loading(bad)
    del good[key]
    with pytest.raises(DataError):rt.check_loading(good)


class Tensor:
    def __init__(self,a):self.a=np.asarray(a);self.shape=self.a.shape
    def __array__(self,dtype=None,copy=None):return np.asarray(self.a,dtype=dtype)
    def to(self,*args,**kwargs):return self
    def __getitem__(self,key):return Tensor(self.a[key])
    def log_softmax(self,axis):
        x=self.a-self.a.max(axis=axis,keepdims=True)
        return Tensor(x-np.log(np.exp(x).sum(axis=axis,keepdims=True)))
    def cpu(self):return self
    def numpy(self):return self.a


def fake_runtime(mask_value=1):
    model_calls=[];processor_calls=[]
    def processor(waveform,**kwargs):
        processor_calls.append(kwargs)
        return NS(input_values=Tensor(waveform[None]),attention_mask=Tensor(np.full((1,len(waveform)),mask_value,dtype=np.int64)))
    def model(**kwargs):
        model_calls.append(kwargs);n=(kwargs['input_values'].shape[1]-400)//320+1
        logits=np.full((1,n,32),-8.,dtype=np.float32);logits[:,:,8]=8.
        return NS(logits=Tensor(logits))
    cuda=NS(synchronize=lambda _:None,reset_peak_memory_stats=lambda _:None,max_memory_allocated=lambda _:123,max_memory_reserved=lambda _:456)
    torch=NS(cuda=cuda,float32=np.float32,inference_mode=nullcontext,isfinite=lambda x:np.isfinite(x.a))
    runtime=rt.Runtime.__new__(rt.Runtime);runtime.torch=torch;runtime.processor=processor;runtime.model=model;runtime.vocab=vocabulary()
    return runtime,processor_calls,model_calls


def pcm(path,count):
    raw=np.arange(count,dtype=np.int16).tobytes()
    with wave.open(str(path),'wb') as audio:audio.setparams((1,2,16000,0,'NONE',''));audio.writeframes(raw)


def test_actual_emissions_passes_attention_mask_and_own_vocab(tmp_path):
    path=tmp_path/'original.wav';pcm(path,1600);runtime,processor_calls,model_calls=fake_runtime()
    p,centers,meta=runtime.emissions(path,1600,context())
    assert processor_calls==[{'sampling_rate':16000,'return_tensors':'pt','padding':False,'return_attention_mask':True}]
    assert len(model_calls)==1 and np.array_equal(np.asarray(model_calls[0]['attention_mask']),np.ones((1,1600)))
    assert np.array_equal(centers,[199.5,519.5,839.5,1159.5]) and np.argmax(p,axis=1).tolist()==[8]*4
    word=NS(word_id='fixed-original',text='A');labels,_,_=targets([word],runtime.vocab)
    assert labels.tolist()==[8]
    details,_=candidates([word],runtime.vocab,p,centers,.1,context())
    assert not details[0]['reasons'] and meta['windows'][0]['attention_mask_passed']


def test_invalid_attention_mask_fails_before_model(tmp_path):
    path=tmp_path/'original.wav';pcm(path,1600);runtime,_,calls=fake_runtime(0)
    with pytest.raises(DataError):runtime.emissions(path,1600,context())
    assert not calls


def test_source_crop_exact_offset_identity_oov_and_reuse(tmp_path):
    path=tmp_path/'original.wav';pcm(path,4000)
    words=[RecognizedWord(word_id='original-a',text='A'),RecognizedWord(word_id='original-oov',text='2')]
    rec=Recording(meeting_id='m',duration_sec=.25,normalized_path=path,normalized_sha256=digest(path),normalized_samples=4000)
    hyp=Recognition(meeting_id='m',duration_sec=.25,model_version='fixed-asr',words=words)
    item=NS(recording=rec,recognition=hyp,chunks=[{'start_sample':0,'end_sample':320,'text':''},
        {'start_sample':320,'end_sample':1920,'text':'A 2'}])
    runtime,_,_=fake_runtime();source={'groups':[(0,320,[]),(320,1920,words)]}
    result,diagnostic=pred.source_prediction(runtime,item,1,source,tmp_path,context(),'smoke')
    assert [(w.word_id,w.text) for w in result.words]==[('original-a','A'),('original-oov','2')]
    assert result.model_version=='fixed-asr' and result.transcript_revision==1 and result.duration_sec==.25
    assert result.words[0].start_sec==(199.5-160)/16000+320/16000
    assert result.words[1].start_sec is result.words[1].end_sec is None and result.words[1].alignment_status=='failed'
    crop=tmp_path/'m.source-001.wav';before=crop.read_bytes();stamp=crop.stat().st_mtime_ns
    pred.crop(item,1,tmp_path)
    assert crop.read_bytes()==before and crop.stat().st_mtime_ns==stamp
    with wave.open(str(crop),'rb') as audio:assert audio.readframes(1600)==np.arange(4000,dtype=np.int16)[320:1920].tobytes()
    pcm(crop,1600)
    with pytest.raises(DataError):pred.crop(item,1,tmp_path)


def test_short_rf_no_padding_no_forward_and_cancel(tmp_path):
    path=tmp_path/'short.wav';pcm(path,399);runtime,_,calls=fake_runtime()
    p,centers,_=runtime.emissions(path,399,context());assert p.shape==(0,32) and not len(centers) and not calls
    c=context();c.stop.set()
    with pytest.raises(Cancelled):runtime.emissions(path,399,c)


@pytest.mark.parametrize('tamper',['identity','source','state','duplicate'])
def test_selected_case_summary_tamper_rejected(tamper):
    cases=[{'meeting_id':'m','word_id':'same-id','source_index':2}]
    old=Word(word_id='same-id',text='A',alignment_status='failed',start_sec=None,end_sec=None)
    new=Word(word_id='same-id',text='A',alignment_status='aligned',start_sec=.25,end_sec=.35)
    source={'m':{'timeline':NS(words=[old])}};outputs={('m',2):(NS(words=[new]),{})}
    expected=[{**cases[0],'base_B':{'alignment_status':'failed','start_sec':None,'end_sec':None},
        'robust_source':{'alignment_status':'aligned','start_sec':.25,'end_sec':.35}}]
    pred.check_selected(expected,cases,outputs,source)
    changed=copy.deepcopy(expected)
    if tamper=='identity':changed[0]['word_id']='other-id'
    elif tamper=='source':changed[0]['source_index']=3
    elif tamper=='state':changed[0]['robust_source']['start_sec']=.30
    else:changed.append(changed[0])
    with pytest.raises(DataError):pred.check_selected(changed,cases,outputs,source)


@pytest.mark.parametrize('tamper',['empty','duplicate','wrong_source','false_flag'])
def test_exact_actual_base_control_set_required(tamper):
    good=[{'meeting_id':'ES2011c','source_index':24,'exact_frozen_B_reproduction':True},
          {'meeting_id':'ES2011d','source_index':2,'exact_frozen_B_reproduction':True}]
    pred.check_controls(good)
    if tamper=='empty':bad=[]
    elif tamper=='duplicate':bad=[good[0],good[0]]
    elif tamper=='wrong_source':bad=copy.deepcopy(good);bad[0]['source_index']=23
    else:bad=copy.deepcopy(good);bad[0]['exact_frozen_B_reproduction']=False
    with pytest.raises(DataError):pred.check_controls(bad)


@pytest.mark.parametrize('failure',['incomplete','native_mismatch'])
def test_full_barrier_rejects_before_runtime(tmp_path,monkeypatch,failure):
    native={'native':'bound'};base={'base':'bound'};common=pred.common_binding(native,base)
    summary={**common,'source_sha256':config.sources(),'working_tree_dirty':False,'all_predictions_published':True,'reference_body_accessed':False}
    if failure=='incomplete':summary['all_predictions_published']=False
    else:summary['native_binding']={'native':'wrong-run'}
    fixed_path=tmp_path/'fixed';fixed_path.mkdir();(fixed_path/'fixed-summary.json').write_text(json.dumps(summary))
    out=tmp_path/'out';monkeypatch.setattr(cli,'dataset_path',lambda s:out if s=='out' else fixed_path)
    monkeypatch.setattr(cli,'inputs',lambda _:([NS()],native,{},base,{},[]))
    monkeypatch.setattr(cli,'Runtime',lambda _:pytest.fail('GPU model must not load'))
    assert cli.main(['full','--fixed','fixed','--output','out'])==1
    assert not (out/'full-summary.json').exists() and (out/'failure.json').exists()


@pytest.mark.parametrize('phase',['fixed','full'])
def test_diagnostic_reference_barrier(tmp_path,monkeypatch,phase):
    monkeypatch.setattr(diag,'inputs',lambda _:([NS()],{}, {}, {}, {}, []))
    monkeypatch.setattr(diag,'SharedDataset',lambda *_:pytest.fail('reference loader must not be reached'))
    if phase=='fixed':monkeypatch.setattr(diag,'load_fixed',lambda *_:(_ for _ in ()).throw(DataError('partial fixed')))
    else:
        monkeypatch.setattr(diag,'load_fixed',lambda *_:({},{}))
        monkeypatch.setattr(diag,'digest',lambda _: 'fixed-sha')
        monkeypatch.setattr(diag,'load_full',lambda *_:(_ for _ in ()).throw(DataError('mixed full run')))
    with pytest.raises(DataError):diag.diagnose(tmp_path,tmp_path,tmp_path,context())


def test_cancel_partial_fixed_has_no_success_marker(tmp_path,monkeypatch):
    monkeypatch.setattr(cli,'dataset_path',lambda _:tmp_path/'out')
    monkeypatch.setattr(cli,'inputs',lambda _:([NS()],{}, {}, {}, {}, []))
    def cancelled(*_):raise InterruptedError('cancel')
    monkeypatch.setattr(cli,'base_controls',cancelled)
    assert cli.main(['fixed','--output','out'])==130
    assert not (tmp_path/'out/fixed-summary.json').exists()
    assert json.loads((tmp_path/'out/failure.json').read_text())['status']=='cancelled'


def test_binding_hash_rejects_before_native_or_reference(monkeypatch):
    monkeypatch.setattr(binding,'digest',lambda _: 'bad')
    monkeypatch.setattr(binding,'bind_native',lambda _:pytest.fail('native should not be opened'))
    with pytest.raises(DataError):binding.inputs(context())


def test_full_rejects_other_fixed_run_before_artifact_access(tmp_path,monkeypatch):
    common=pred.common_binding({'native':'frozen'},{'base':'frozen'})
    summary={**common,'source_sha256':config.sources(),'working_tree_dirty':False,
        'all_predictions_published':True,'reference_body_accessed':False,'fixed_summary_file_sha256':'wrong-fixed-run'}
    monkeypatch.setattr(pred,'read',lambda _:summary)
    monkeypatch.setattr(pred,'digest',lambda _:pytest.fail('no artifacts should be opened'))
    with pytest.raises(DataError):pred.load_full(tmp_path,[],common,'actual-fixed-sha',context())


def test_download_hash_size_cache_and_extra_pickle(tmp_path,monkeypatch):
    raw=b'original synthetic safetensor bytes';spec={'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(art,'LOCK',{'model_id':'facebook/wav2vec2-large-robust-ft-libri-960h','revision':'a'*40,'files':{'model.safetensors':spec}})
    class Response(io.BytesIO):headers={'Content-Length':str(len(raw))}
    root=tmp_path/'good';calls=[]
    def opener(url,**_):calls.append(url);return Response(raw)
    assert art.acquire(threading.Event(),root=root,opener=opener)==root
    art.acquire(threading.Event(),root=root,opener=lambda *_:pytest.fail('verified cache must be reused'))
    assert len(calls)==1 and (root/'model.safetensors').read_bytes()==raw
    (root/'pytorch_model.bin').write_bytes(b'pickle forbidden')
    with pytest.raises(DataError):art.validate(root)
    with pytest.raises(DataError):art.acquire(threading.Event(),root=tmp_path/'bad',opener=lambda *a,**k:Response(b'x'*len(raw)))
    assert not (tmp_path/'bad/model.safetensors').exists()


def test_raw_and_candidate_reference_counts_differ_without_faking_times():
    word=Word(word_id='a',text='A',alignment_status='failed',start_sec=None,end_sec=None)
    timeline=NS(words=[word]);details=[{'candidate_start_sec':1.,'candidate_end_sec':1.1}]
    pair=[{'word_index':0,'start_sec':1.,'end_sec':1.1}]
    assert len(diag.values(pair,timeline,details,'raw'))==1
    assert diag.values(pair,timeline,details,'candidate')==[]


def test_fixed_id_list_and_legacy_identities_are_unchanged():
    from meettrace_alignment.window_experiment import experiment_identity
    from meettrace_alignment_audit.protocol import identity as audit_identity
    cases=json.loads((config.ROOT/'fixed-cases.json').read_text())['cases']
    assert len(cases)==107 and len({(c['meeting_id'],c['word_id']) for c in cases})==107
    assert len({(c['meeting_id'],c['source_index']) for c in cases})==81
    assert all(set(c)=={'meeting_id','word_id','source_index'} for c in cases)
    assert experiment_identity()=='cec29151a6e85691da9d6ec83a4eb81ccd53f905049b66e4cee1c3a448b9c7fd'
    assert audit_identity()=='6ae73c364d220e4040ed9118a839c5cb04adc7b6bdda8da0a668193fcafbb7b8'
    assert config.PROTOCOL['inference_config_overrides']=={}
