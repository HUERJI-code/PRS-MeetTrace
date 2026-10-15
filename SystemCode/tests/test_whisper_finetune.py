"""Original synthetic logic/IO tests. No torch import, model forward or GPU."""
import copy
import json
import math
from pathlib import Path
import random
import signal
import sys
import threading
import time
import wave
from types import SimpleNamespace
import numpy as np
import pytest
from pydantic import ValidationError
from safetensors.numpy import save_file
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_data.io import DataError, digest
from meettrace_whisper_finetune.config import TrainConfig, sources
from meettrace_whisper_finetune.data import partition, pad_labels, target_labels, configure_target_tokenizer, validate_arrays, validate_cache, load_batch
from meettrace_whisper_finetune.engine import train_epoch, permutation, choose_checkpoint, UnsafeStepError
from meettrace_whisper_finetune.state import validate_state, publish_checkpoint, read_checkpoint, optimizer_pack, restore_optimizer, SCHEMA


def context():
    return Context(threading.Event(), time.monotonic() + 30)


def event(name, start, end, agent='A', index=0):
    return {'id': name, 'start': start, 'end': end, 'agent': agent, 'source_index': index, 'text': name}


def test_partition_all_speakers_shared_endpoints_zero_points_and_full_coverage():
    ev = [event('first',0,100),event('ends-at-cut',470000,479000),
          event('cut-word',479000,490000),event('overlap',478000,485000,'B'),
          event('zero',500000,500000),event('last',999900,1000000),
          event('terminal-zero',1000000,1000000)]
    windows, fallback = partition(1000000,ev)
    assert not fallback
    assert windows[0]['end_sample'] == 470000
    assert windows[0]['start_sample'] == 0 and windows[-1]['end_sample'] == 1000000
    assert all(a['end_sample']==b['start_sample'] for a,b in zip(windows,windows[1:]))
    assert all(0<w['end_sample']-w['start_sample']<=480000 for w in windows)
    assigned = [e['id'] for w in windows for e in w['events']]
    assert sorted(assigned) == sorted(e['id'] for e in ev)
    for w in windows:
        assert all(w['start_sample']<=e['start']<=e['end']<=w['end_sample'] for e in w['events'])


def test_partition_same_time_order_and_empty_audio_windows():
    ev = [event('B',100,200,'B'), event('A2',100,200,'A',2),event('A1',100,200,'A',1)]
    windows,_ = partition(1000000,ev)
    assert [e['id'] for e in windows[0]['events']] == ['A1','A2','B']
    assert sum(not w['events'] for w in windows) == 2


def test_unavoidable_boundary_is_explicit_not_silent_drop():
    windows,fallback=partition(1000000,[event('long',0,900000)])
    assert fallback == [{'sample':480000,'word_ids':['long']}]
    assert sum(len(w['events']) for w in windows)==1


@pytest.mark.parametrize('events',[ [event('x',2,1)], [event('x',-1,1)],
    [event('x',0,2),event('x',2,3)], [event('x',0,1.0)] ])
def test_partition_rejects_bad_events(events):
    with pytest.raises(DataError):partition(10,events)


class TargetTokenizer:
    eos_token_id=50257
    prefix_tokens=[50258,50259,50359,50363]
    def __init__(self):self.backend_prefix=[50258,50363]
    def set_prefix_tokens(self,**kwargs):
        assert kwargs==dict(language='english',task='transcribe',predict_timestamps=False)
        self.backend_prefix=self.prefix_tokens.copy()
    def convert_tokens_to_ids(self,token):
        return dict(zip(('<|startoftranscript|>','<|en|>','<|transcribe|>','<|notimestamps|>','<|endoftext|>'),
                        (50258,50259,50359,50363,50257)))[token]
    def __call__(self,text,truncation):
        assert truncation is False
        return SimpleNamespace(input_ids=self.backend_prefix+([7] if text else [])+[50257])


def test_ignored_processor_kwargs_require_actual_backend_prefix_rebuild():
    tok=TargetTokenizer()  # correct public properties, stale fast backend
    assert tok.prefix_tokens==[50258,50259,50359,50363]
    with pytest.raises(DataError):target_labels(tok,'hello',50258)
    proof=configure_target_tokenizer(tok)
    assert proof['actual_empty_ids']==[50258,50259,50359,50363,50257]
    assert target_labels(tok,'hello',50258)==[50259,50359,50363,7,50257]
    tok.set_prefix_tokens=lambda **kwargs:None
    tok.backend_prefix=[50258,50363]
    with pytest.raises(DataError,match='actual target backend'):configure_target_tokenizer(tok)


def test_eos_pad_same_id_and_bos_removed_exactly_once():
    tok=TargetTokenizer();configure_target_tokenizer(tok)
    full=target_labels(tok,'hello',50258);empty=target_labels(tok,'',50258)
    assert full==[50259,50359,50363,7,50257]
    assert empty==[50259,50359,50363,50257]
    labels=pad_labels([full,empty],50257)
    assert labels.tolist()==[full,empty+[-100]]
    assert int((labels!=-100).sum())==9
    class TooLong(TargetTokenizer):
        def __call__(self,*a,**k):return SimpleNamespace(input_ids=self.prefix_tokens+[7]*445+[50257])
    with pytest.raises(DataError):target_labels(TooLong(),'x',50258)
    class Exact(TargetTokenizer):
        def __call__(self,*a,**k):return SimpleNamespace(input_ids=self.prefix_tokens+[7]*444+[50257])
    assert len(target_labels(Exact(),'x',50258))==448


@pytest.mark.parametrize('ids',[[50258,50363,7,50257], [50258,50259,50359,50363,50258,50257],
    [50258,50259,50359,50363,7], [50258,50259,50359,50363,True,50257]])
def test_target_rejects_incomplete_prefix_body_special_or_missing_eos(ids):
    class Bad:
        eos_token_id=50257
        def __call__(self,*a,**k):return SimpleNamespace(input_ids=ids)
    with pytest.raises(DataError):target_labels(Bad(),'x',50258)


@pytest.mark.parametrize('value',[{'batch_size':True},{'seed':0.0},{'epochs':2},{'precision':'fp16'},
    {'learning_rate':1},{'unknown':1}])
def test_training_config_no_implicit_tuning(value):
    with pytest.raises(ValidationError):TrainConfig.model_validate(value)


class ScalarBackend:
    def __init__(self, tokens, gradients):
        self.tokens,self.gradients=tokens,gradients
        self.rng=0;self.weight=0.;self.grad=0.;self.steps=[];self.norms=[];self.clips=0
        self.after_backward=lambda:None
    def capture_rng(self):return {'counter':self.rng}
    def restore_rng(self,r):self.rng=r['counter']
    def zero_grad(self):self.grad=0.
    def backward(self,indices):
        self.rng+=1
        self.grad+=sum(self.tokens[i]*self.gradients[i] for i in indices)
        self.after_backward()
        return sum(self.tokens[i]*(i+1) for i in indices),sum(self.tokens[i] for i in indices)
    def normalize_gradients(self,tokens):self.grad/=tokens;self.norms.append(self.grad)
    def clip_gradients(self,limit):self.clips+=1;return abs(self.grad)
    def step(self,lr):self.weight-=lr*self.grad;self.steps.append((lr,self.grad))


def engine_state(count):
    return {'permutation':list(range(count)),'cursor':0,'updates':0,'epoch':0,'rng':{'counter':0},'phase':'train'}


def test_all_groups_and_partial_group_token_weighted_once():
    tokens=[1,9,2,8,3,7,4,6,1,5]
    gradients=[.01*(i+1) for i in range(10)]
    backend=ScalarBackend(tokens,gradients);saved=[];logs=[];state=engine_state(10)
    train_epoch(state,backend,TrainConfig(),context(),lambda s:saved.append(copy.deepcopy(s)),logs.append)
    assert backend.norms==pytest.approx([sum(tokens[i]*gradients[i] for i in range(8))/sum(tokens[:8]),
        sum(tokens[i]*gradients[i] for i in range(8,10))/sum(tokens[8:])])
    assert backend.clips==2 and len(backend.steps)==2
    assert logs[0]['valid_tokens']==40 and logs[1]['valid_tokens']==6
    assert logs[0]['token_mean_loss']==pytest.approx(sum(tokens[i]*(i+1) for i in range(8))/40)
    assert state['cursor']==10 and state['updates']==2 and state['phase']=='evaluate'


def test_partial_group_cancel_rolls_rng_cursor_weights_and_saves_safe_state():
    backend=ScalarBackend([1]*10,[.1]*10);ctx=context();state=engine_state(10);saved=[]
    backend.after_backward=ctx.stop.set
    with pytest.raises(Cancelled):train_epoch(state,backend,TrainConfig(),ctx,lambda s:saved.append(copy.deepcopy(s)),lambda x:None)
    assert backend.weight==0 and backend.rng==0 and backend.grad==0 and not backend.steps
    assert saved[-1]['cursor']==0 and saved[-1]['updates']==0 and saved[-1]['rng']=={'counter':0}


def test_between_steps_cancel_saves_latest_commit_then_resume_same_cursor():
    tokens=[1]*12;gradients=[i/100 for i in range(12)]
    backend=ScalarBackend(tokens,gradients);ctx=context();saved=[];state=engine_state(12)
    def log(value):ctx.stop.set()
    with pytest.raises(Cancelled):train_epoch(state,backend,TrainConfig(),ctx,lambda s:saved.append(copy.deepcopy(s)),log)
    assert saved[-1]['cursor']==8 and saved[-1]['updates']==1 and len(backend.steps)==1
    resumed=ScalarBackend(tokens,gradients);resumed.weight=backend.weight;resumed.restore_rng(saved[-1]['rng'])
    train_epoch(saved[-1],resumed,TrainConfig(),context(),lambda s:None,lambda x:None)
    complete=ScalarBackend(tokens,gradients)
    train_epoch(engine_state(12),complete,TrainConfig(),context(),lambda s:None,lambda x:None)
    assert resumed.weight==complete.weight and resumed.rng==complete.rng


def test_optimizer_failure_never_publishes_partially_written_weights():
    backend=ScalarBackend([1]*8,[.1]*8);saved=[];state=engine_state(8)
    def broken(lr):backend.weight=999;raise RuntimeError('partial optimizer failure')
    backend.step=broken
    with pytest.raises(UnsafeStepError):train_epoch(state,backend,TrainConfig(),context(),lambda s:saved.append(s),lambda x:None)
    assert not saved and state['updates']==0 and state['cursor']==0 and backend.weight==999


def rng_fixture():
    py=json.loads(json.dumps(random.Random(0).getstate()));np_state=np.random.RandomState(0).get_state()
    return {'python':py,'numpy':[np_state[0],np_state[1].tolist(),np_state[2],np_state[3],float(np_state[4])],
            'torch':[0,1],'cuda':[[2,3]]}


def resume_state(count=10):
    return {'schema':SCHEMA,'binding':{'run_id':'own'},'updates':0,'epoch':0,'cursor':0,
        'permutation':permutation(count,0,0),'rng':rng_fixture(),'phase':'train','completed_epochs':0,
        'no_improvement_epochs':0,'wall_seconds_used':0.0,
        'epoch_loss_sum':0.0,'epoch_valid_tokens':0,'epoch_history':[],
        'best':{'checkpoint':'pretrained','errors':6238,'reference_words':16390,'epoch':0,
                'evaluation_sha256':'a'*64,'weights_sha256':'b'*64}}


def test_strict_resume_counters_shuffle_done_and_best():
    state=resume_state();assert validate_state(state,{'run_id':'own'},10)
    for updates in [{'updates':1},{'cursor':1},{'epoch':1},{'completed_epochs':1},{'phase':'done'},
        {'no_improvement_epochs':1},{'permutation':list(range(10))},{'updates':True},
        {'rng':{'evil':'state'}},{'wall_seconds_used':float('inf')}]:
        with pytest.raises(DataError):validate_state({**state,**updates},{'run_id':'own'},10)
    with pytest.raises(DataError):validate_state(state,{'run_id':'other'},10)
    done=copy.deepcopy(state);done.update(phase='done',epoch=2,completed_epochs=2,updates=4,
        no_improvement_epochs=2,permutation=permutation(10,0,2))
    corpus={'substitutions':2062,'deletions':3608,'insertions':568,'reference_words':16390,
            'hypothesis_words':13350,'errors':6238,'wer':6238/16390}
    done['epoch_history']=[{'epoch':i,'loss_sum':1.0,'valid_tokens':1,'token_mean_loss':1.0,
                          'corpus':corpus,'selected_epoch':0} for i in (1,2)]
    assert validate_state(done,{'run_id':'own'},10)
    done['best']['checkpoint']='../foreign'
    with pytest.raises(DataError):validate_state(done,{'run_id':'own'},10)


def writer(path):
    save_file({'weight':np.arange(3,dtype=np.float32)},str(path/'model.safetensors'))
    (path/'config.json').write_text('{}')
    (path/'generation_config.json').write_text('{}')


def test_immutable_safe_checkpoint_roundtrip_wrong_run_tamper_and_partial(tmp_path):
    run=tmp_path/'run';root=run/'checkpoints';state=resume_state()
    cp=publish_checkpoint(root,state,writer,{}, {'schema':'named-adamw-v1','parameters':[],'lr':1e-5})
    loaded,arrays,meta=read_checkpoint(cp,run,{'run_id':'own'},10)
    assert loaded==state and not arrays
    cp2=publish_checkpoint(root,state,writer,{},meta)
    assert cp2!=cp and cp.is_dir()
    with pytest.raises(DataError):read_checkpoint(cp,run,{'run_id':'other'},10)
    with pytest.raises(DataError):read_checkpoint(cp,tmp_path/'foreign',{'run_id':'own'},10)
    partial=root/'.partial-owned';partial.mkdir()
    with pytest.raises(DataError):read_checkpoint(partial,run,{'run_id':'own'},10)
    (cp/'model.safetensors').write_bytes(b'changed')
    with pytest.raises(DataError):read_checkpoint(cp,run,{'run_id':'own'},10)


class ArrayTensor:
    def __init__(self,value):self.value=np.asarray(value,dtype=np.float32)
    @property
    def shape(self):return self.value.shape
    @property
    def dtype(self):return 'torch.float32'
    @property
    def device(self):return 'cuda:0'
    requires_grad=True
    def detach(self):return self
    def cpu(self):return self
    def contiguous(self):return self
    def numpy(self):return self.value
    def to(self,*a):return self


def test_optimizer_name_shape_dtype_count_and_step_are_checked(monkeypatch):
    p=ArrayTensor([1.,2.]);model=SimpleNamespace(named_parameters=lambda:[('p',p)])
    optimizer=SimpleNamespace(param_groups=[{'params':[p],'lr':1e-6}],state={p:{
        'exp_avg':ArrayTensor([.1,.2]),'exp_avg_sq':ArrayTensor([.3,.4]),'step':ArrayTensor(1)}})
    tensors,metadata=optimizer_pack(model,optimizer,1)
    fake_torch=SimpleNamespace(from_numpy=lambda v:ArrayTensor(v))
    monkeypatch.setitem(sys.modules,'torch',fake_torch)
    restore_optimizer(model,optimizer,tensors,metadata,1,1e-6)
    for bad in [dict(tensors,**{'p::exp_avg':np.ones(3,dtype=np.float32)}),
                dict(tensors,**{'p::step':np.array(2,dtype=np.float32)}),
                dict(tensors,**{'extra':np.array(0,dtype=np.float32)}),
                dict(tensors,**{'p::exp_avg_sq':np.array([-1.,0.],dtype=np.float32)})]:
        with pytest.raises(DataError):restore_optimizer(model,optimizer,bad,metadata,1,1e-6)
    badmeta=copy.deepcopy(metadata);badmeta['parameters'][0]['name']='foreign'
    with pytest.raises(DataError):restore_optimizer(model,optimizer,tensors,badmeta,1,1e-6)


def test_feature_shape_finite_mask_and_cache_hash_checked(tmp_path):
    from meettrace_asr.config import canonical_hash,LOCK
    arrays={'features':np.zeros((80,3000),dtype=np.float32),'attention_mask':np.r_[1,np.zeros(2999,dtype=np.int64)]}
    validate_arrays(arrays,160)
    bad={**arrays,'features':np.full((80,3000),np.nan,dtype=np.float32)}
    with pytest.raises(DataError):validate_arrays(bad,160)
    with pytest.raises(DataError):validate_arrays({**arrays,'attention_mask':np.ones(3000,dtype=np.int64)},160)
    plan={'samples':[{'sample_id':'one','start_sample':0,'end_sample':160,'labels':[2,9]}]}
    path=tmp_path/'one.safetensors';save_file(arrays,str(path))
    manifest={'plan_sha256':canonical_hash(plan),'base_lock_sha256':canonical_hash(LOCK),
        'files':{path.name:{'bytes':path.stat().st_size,'sha256':digest(path)}}}
    (tmp_path/'manifest.json').write_text(json.dumps(manifest))
    assert validate_cache(plan,tmp_path)==manifest
    assert load_batch(plan,[0],tmp_path,manifest)['labels'].tolist()==[[2,9]]
    path.write_bytes(b'changed')
    with pytest.raises(DataError):load_batch(plan,[0],tmp_path,manifest)


def test_checkpoint0_ties_select_earlier_and_denominator_must_match():
    base={'errors':6238,'reference_words':16390,'checkpoint':'pretrained'}
    assert choose_checkpoint(base,{**base,'checkpoint':'fine'}) is base
    better={**base,'errors':6200,'checkpoint':'fine'}
    assert choose_checkpoint(base,better) is better
    with pytest.raises(DataError):choose_checkpoint(base,{**better,'reference_words':1})


def test_source_binding_includes_wrapper_and_all_package_modules():
    values=sources()
    assert 'run_whisper_finetune.py' in values
    assert 'meettrace_whisper_finetune/runner.py' in values
    assert all(len(s)==64 for s in values.values())


def test_train_selection_and_reference_admission_before_target_creation():
    from meettrace_whisper_finetune.data import build_plan, TRAIN
    class Dataset:
        def inference_inputs(self,split):
            assert split=='train'
            return [{'meeting_id':mid,'split':'dev'} for mid in TRAIN]
        def reference(self,*args):pytest.fail('must reject dev before reading labels')
    with pytest.raises(DataError):build_plan(Dataset(),None,1,TrainConfig())
    class Missing(Dataset):
        def inference_inputs(self,split):return [{'meeting_id':'ES2004a','split':'test'}]
    with pytest.raises(DataError):build_plan(Missing(),None,1,TrainConfig())


def test_loading_info_requires_every_list_empty_even_tied_projection():
    from meettrace_whisper_finetune.evaluation import validate_loading_info
    empty={k:[] for k in ('unexpected_keys','mismatched_keys','error_msgs','missing_keys')}
    validate_loading_info(empty)
    for key in empty:
        with pytest.raises(DataError):validate_loading_info({**empty,key:['proj_out.weight']})
    with pytest.raises(DataError):validate_loading_info({**empty,'extra':[]})


def test_checkpoint0_parity_calls_new_wrapper_and_compares_segments(tmp_path,monkeypatch):
    from meettrace_whisper_finetune import evaluation as e
    from meettrace_asr.config import canonical_hash
    generation={'raw_generation_calls':[{'raw_token_ids':[1,9],'ended_with_eos':True}],
                'segments':[{'start':0.,'end':.01,'text':'synthetic'}]}
    prediction={'audio_sha256':'a'*64,'chunks':[{'start_sample':0,'end_sample':160,'text':'synthetic','generation':generation}]}
    (tmp_path/'ES2011a.prediction.json').write_text(json.dumps(prediction))
    audio=tmp_path/'input.wav'
    with wave.open(str(audio),'wb') as w:
        w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(b'\0\0'*160)
    prediction['audio_sha256']=digest(audio)
    (tmp_path/'ES2011a.prediction.json').write_text(json.dumps(prediction))
    summary={'meetings':[{'meeting_id':'ES2011a','prediction_sha256':canonical_hash(prediction)}]}
    monkeypatch.setattr(e,'baseline_record',lambda:(tmp_path,summary))
    monkeypatch.setattr(e,'dataset_path',lambda _:audio)
    calls=[]
    class NewWrapper:
        def __init__(self,cp,binding,ctx):
            calls.append((cp,binding));self.loading_info={k:[] for k in ('missing_keys','unexpected_keys','error_msgs','mismatched_keys')}
            self.model=SimpleNamespace(config=SimpleNamespace(use_cache=True,_attn_implementation='eager'),
                training=False,parameters=lambda:[SimpleNamespace(dtype='torch.float16')],
                generation_config=SimpleNamespace(to_dict=lambda:{}))
            self.weight_identity={'weights_sha256':'b'*64}
        def decode(self,values,ctx):
            assert len(values)==160;self.last_decode=copy.deepcopy(generation);return 'synthetic'
    monkeypatch.setattr(e,'FineTunedNativeRuntime',NewWrapper)
    monkeypatch.setattr(e,'NativeRuntime',lambda *a:pytest.fail('old-runtime self-test is insufficient'))
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda:None)))
    proof=e.verify_base_parity(context(),tmp_path/'checkpoint0',{'run_id':'own'})
    assert calls==[(tmp_path/'checkpoint0',{'run_id':'own'})] and proof['inference_use_cache'] is True
    class Wrong(NewWrapper):
        def decode(self,v,c):
            text=super().decode(v,c);self.last_decode['segments'][0]['end']=.02;return text
    monkeypatch.setattr(e,'FineTunedNativeRuntime',Wrong)
    with pytest.raises(DataError):e.verify_base_parity(context(),tmp_path/'checkpoint0',{'run_id':'own'})


def test_dev_predictions_precede_references_and_cancel_has_no_summary(tmp_path):
    from meettrace_whisper_finetune.evaluation import evaluate_dev
    entries=[{'meeting_id':'ES2011'+c,'audio_path':'synthetic','audio_sha256':'a'*64,'duration_sec':1.0} for c in 'abcd']
    counts=[4097,4097,4097,4099]
    calls=[];ctx=context();out=tmp_path/'ok'
    class Dataset:
        def inference_inputs(self,split):assert split=='dev';return entries
        def reference(self,mid):
            assert len(calls)==4 and len(list(out.glob('*.prediction.json')))==4
            n=counts['abcd'.index(mid[-1])]
            return {'speakers':[{'agent':'A','words':[{'lexical':True,'text':'a','time':{'start_sec':i/10000}} for i in range(n)]}]}
    class Runtime:
        model_version='synthetic-ft'
        weight_identity={'training_binding':{'source_sha256':sources()}}
        def infer(self,path,context,progress):
            i=len(calls);calls.append(path);progress(1,1)
            return {'audio_sha256':'a'*64,'duration_sec':1.0,'samples':16000,'text':' '.join(['a']*counts[i]),
                'chunks':[{'generation':{'possible_token_cap':False,'segments':[]}}]}
    result=evaluate_dev(Runtime(),Dataset(),out,ctx)
    assert result['corpus']['reference_words']==16390 and result['corpus']['errors']==0
    calls.clear();cancelled=tmp_path/'cancelled'
    class CancelRuntime(Runtime):
        def infer(self,path,context,progress):
            result=super().infer(path,context,progress);context.stop.set();return result
    with pytest.raises(Cancelled):evaluate_dev(CancelRuntime(),Dataset(),cancelled,ctx)
    assert not (cancelled/'summary.json').exists()


def test_cli_does_not_mutate_existing_foreign_run_and_restores_handlers(tmp_path,monkeypatch):
    from meettrace_whisper_finetune import cli
    monkeypatch.setattr(cli,'dataset_path',lambda _:tmp_path)
    monkeypatch.setattr(cli,'prepare',lambda *a:(_ for _ in ()).throw(DataError('exists')))
    handlers={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    assert cli.main(['prepare','--run','Dataset/run'])==1
    assert not list(tmp_path.iterdir())
    assert all(signal.getsignal(s) is h for s,h in handlers.items())


@pytest.mark.parametrize('fail',[False,True])
def test_model_writer_prevents_legacy_migration_and_restores_both_live_objects(tmp_path,fail):
    from meettrace_whisper_finetune.runner import model_writer
    class Config:
        use_cache=False
        suppress_tokens=[1]
        def _get_non_default_generation_parameters(self):
            return {'suppress_tokens':self.suppress_tokens} if self.suppress_tokens is not None else {}
    class Model:
        config=Config()
        generation_config=SimpleNamespace(suppress_tokens=[1,50358,50359])
        def save_pretrained(self,path,safe_serialization):
            assert safe_serialization is True and self.config.use_cache is True
            # Exact 4.57.6 migration behavior: legacy values override generation.
            for name,value in self.config._get_non_default_generation_parameters().items():
                setattr(self.generation_config,name,value);setattr(self.config,name,None)
            assert self.generation_config.suppress_tokens==[1,50358,50359]
            if fail:raise OSError('synthetic disk failure')
            writer(path)
    model=Model();original_config=model.config;original_generation=model.generation_config
    if fail:
        with pytest.raises(OSError):model_writer(model)(tmp_path)
    else:model_writer(model)(tmp_path)
    assert model.config is original_config and model.generation_config is original_generation
    assert model.config.use_cache is False and model.config.suppress_tokens==[1]
    assert model.generation_config.suppress_tokens==[1,50358,50359]


@pytest.mark.parametrize('peak_bytes',[1000000,27*1024**3])
def test_smoke_three_updates_then_same_run_resume_no_replay_or_false_three_epochs(tmp_path,monkeypatch,peak_bytes):
    """Real runner/checkpoint IO; replace ONLY tensor model/backend and GPU APIs."""
    from meettrace_whisper_finetune import runner as r
    from meettrace_data.io import write_json
    binding={'run_id':'synthetic-own','source_sha256':sources(),'baseline_summary_sha256':'a'*64}
    plan={'samples':[{'sample_id':str(i),'split':'train'} for i in range(524)]}
    monkeypatch.setattr(r,'open_run',lambda run:(TrainConfig(),binding,plan))
    monkeypatch.setattr(r,'validate_base',lambda:tmp_path/'base')
    monkeypatch.setattr(r,'configure_environment',lambda _:None)
    monkeypatch.setattr(r,'repository_freeze',lambda b:None)
    monkeypatch.setattr(r,'training_settings',lambda *a:{'synthetic':True})
    monkeypatch.setattr(r.importlib.metadata,'version',lambda p:p+'-synthetic')
    monkeypatch.setattr(r,'capture_rng',rng_fixture)
    monkeypatch.setattr(r,'restore_rng',lambda _:None)
    monkeypatch.setattr(r,'verify_base_parity',lambda ctx,cp,b:{'loading_info':{},'inference_use_cache':True})
    monkeypatch.setattr(r,'verify_model_configs',lambda cp:None)
    cuda=SimpleNamespace(empty_cache=lambda:None,reset_peak_memory_stats=lambda _:None,
        max_memory_allocated=lambda _:peak_bytes,max_memory_reserved=lambda _:peak_bytes+1000000,
        get_device_name=lambda _:'Synthetic CUDA',get_device_capability=lambda _:(12,0),is_bf16_supported=lambda:True)
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=cuda,version=SimpleNamespace(cuda='synthetic')))
    class Param:
        requires_grad=True
        def numel(self):return 3
    class Model:
        def __init__(self):
            self.config=SimpleNamespace(use_cache=False,_get_non_default_generation_parameters=lambda:{},to_dict=lambda:{'use_cache':self.config.use_cache})
            self.generation_config=SimpleNamespace(to_dict=lambda:{'fixed':'native'})
            self._meettrace_loading_info={k:[] for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')}
        def parameters(self):return [Param()]
        def named_parameters(self):return [('p',Param())]
        def save_pretrained(self,path,safe_serialization):
            assert safe_serialization and self.config.use_cache is True;writer(path)
    monkeypatch.setattr(r,'load_training_model',lambda *a:(Model(),SimpleNamespace()))
    monkeypatch.setattr(r,'optimizer_pack',lambda model,opt,updates:({}, {'schema':'synthetic','updates':updates}))
    monkeypatch.setattr(r,'restore_optimizer',lambda *a:None)
    visits=[]
    class Backend(ScalarBackend):
        def __init__(self,*args):super().__init__([1]*524,[.1]*524)
        def backward(self,indices):visits.extend(indices);return super().backward(indices)
        def capture_rng(self):return rng_fixture()
        def restore_rng(self,state):pass
    monkeypatch.setattr(r,'TorchBackend',Backend)
    monkeypatch.setattr(r,'FineTunedNativeRuntime',lambda *a:SimpleNamespace())
    def evaluate(runtime,dataset,out,ctx):
        out.mkdir(parents=True)
        result={'corpus':{'substitutions':2062,'deletions':3608,'insertions':568,'reference_words':16390,
            'hypothesis_words':13350,'errors':6238,'wer':6238/16390}}
        write_json(out/'summary.json',result);return result
    monkeypatch.setattr(r,'evaluate_dev',evaluate)
    monkeypatch.setattr(r,'SharedDataset',lambda *a:None)
    run=tmp_path/'run';run.mkdir()
    if peak_bytes>26*1024**3:
        with pytest.raises(DataError):r.train(run,context(),smoke=True,attempt_id='first')
        assert len(visits)==8 and not (run/'smoke.json').exists() and not (run/'summary.json').exists()
        states=[load_json_local(p/'state.json') for p in (run/'checkpoints').iterdir() if p.name.startswith('step-')]
        assert any(s['updates']==1 and s['cursor']==8 for s in states)
        return
    smoke=r.train(run,context(),smoke=True,attempt_id='first')
    assert smoke['updates']==3 and smoke['cursor']==24 and smoke['phase']=='train' and smoke['completed_epochs']==0
    assert not (run/'summary.json').exists() and len(visits)==24
    assert visits==permutation(524,0,0)[:24]
    with pytest.raises(DataError):r.train(run,context(),resume=load_json_local(run/'base-wrapper-parity.json')['checkpoint'],attempt_id='rewind')
    final=r.train(run,context(),resume=smoke['checkpoint'],attempt_id='continue')
    assert visits==permutation(524,0,0)+permutation(524,0,1)
    assert final['updates']==132 and final['completed_epochs']==2 and final['early_stopped']
    assert final['completed_three_epochs'] is False and final['best']['checkpoint']=='pretrained'
    assert final['wall_seconds']>=smoke['wall_seconds_used']


def load_json_local(path):
    return json.loads(path.read_text(encoding='utf8'))


def test_repository_freeze_rejects_head_or_unrelated_dirty_files(monkeypatch):
    from meettrace_whisper_finetune import runner as r
    binding={'code_sha':'reviewed','source_sha256':sources()}
    outputs={'rev-parse':'reviewed\n','status':''}
    monkeypatch.setattr(r.subprocess,'check_output',lambda args,**kwargs:outputs[args[1]])
    r.repository_freeze(binding)
    outputs['status']=' M unrelated-document.md\n'
    with pytest.raises(DataError):r.repository_freeze(binding)
    outputs['status']='';outputs['rev-parse']='different-head\n'
    with pytest.raises(DataError):r.repository_freeze(binding)
