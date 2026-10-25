"""Original portable-bundle/PCM/logit/lifecycle tests; no real models, AMI or GPU."""
import copy
import json
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace as NS
import wave
import weakref
import numpy as np
import pytest
from safetensors.numpy import save_file
from tokenizers import Tokenizer,models
from meettrace_backend.pipeline.contracts import Context,Cancelled,Recognition,RecognizedWord
from meettrace_data.io import DataError,digest,write_json
from meettrace_inference import bundle as b,service as s,lifecycle as life,policy as policy,cli,runtime as rt


def context():return Context(threading.Event(),time.monotonic()+60)


def pcm(path,samples=1600):
    with wave.open(str(path),'wb') as handle:
        handle.setparams((1,2,16000,0,'NONE',''));handle.writeframes(np.arange(samples,dtype=np.int16).tobytes())
    return s.recording_from_audio(path,'generic-original-fixture')


@pytest.fixture
def portable(tmp_path,monkeypatch):
    """Tiny original safetensors + real tokenizer backend; synthetic export inputs."""
    assets=tmp_path/'assets';(assets/'asr').mkdir(parents=True);(assets/'alignment').mkdir()
    for kind in ('asr','alignment'):
        save_file({'matrix':np.arange(6,dtype=np.float32).reshape(2,3)},assets/kind/'model.safetensors')
        (assets/kind/'config.json').write_text('{}',encoding='utf8')
    vocab={'<pad>':0,'A':1,'|':2};(assets/'alignment/vocab.json').write_text(json.dumps(vocab),encoding='utf8')
    tokens={f'original-synthetic-{i}':i for i in range(50364)}
    for name,index in [('<|startoftranscript|>',50258),('<|en|>',50259),('<|transcribe|>',50359),('<|notimestamps|>',50363),('<|endoftext|>',50257)]:
        del tokens[f'original-synthetic-{index}'];tokens[name]=index
    Tokenizer(models.WordLevel(tokens,unk_token='original-synthetic-0')).save(str(assets/'asr/tokenizer.json'))
    lock=copy.deepcopy(b.selection());lock['files']={};lock['export_sources']={}
    for path in sorted(assets.rglob('*')):
        if path.is_file():
            name=path.relative_to(assets).as_posix()
            lock['files'][name]={'bytes':path.stat().st_size,'sha256':digest(path)}
            lock['export_sources'][name]=path.relative_to(tmp_path).as_posix()
    lock['tensors']={kind+'/model.safetensors':{'matrix':{'dtype':'F32','shape':[2,3]}} for kind in ('asr','alignment')}
    weight=lock['weight_identity']
    documents={
        'training_plan':{},
        'training_identity':{'plan_sha256':weight['training_plan_sha256'],'update':252,'maximum_updates':252,'weights_sha256':weight['weights_sha256']},
        'training_binding':weight['training_binding'],
        'selection_pointer':{'winner':'medium_full','training_update':252,'weights_sha256':weight['weights_sha256'],'training_plan_sha256':weight['training_plan_sha256']}}
    lock['provenance_documents']={}
    for name,value in documents.items():
        path=tmp_path/(name+'.json');path.write_text(json.dumps(value),encoding='utf8')
        lock['provenance_documents'][name]={'path':path.name,'sha256':digest(path)}
    # Fixture plan is independent of the actual training plan while retaining its binding checks.
    plan_sha=lock['provenance_documents']['training_plan']['sha256']
    weight['training_plan_sha256']=plan_sha;weight['training_binding']['plan_sha256']=plan_sha
    documents['training_identity']['plan_sha256']=plan_sha;documents['selection_pointer']['training_plan_sha256']=plan_sha
    for name,value in documents.items():
        path=tmp_path/(name+'.json');path.write_text(json.dumps(value),encoding='utf8');lock['provenance_documents'][name]['sha256']=digest(path)
    lock['weight_identity_sha256']=policy.canonical_hash(weight)
    version=policy.ASR_PREFIX+lock['weight_identity_sha256'][:32]
    monkeypatch.setattr(b,'ASR_VERSION',version);monkeypatch.setattr(policy,'ASR_VERSION',version)
    monkeypatch.setattr(s,'ASR_VERSION',version);monkeypatch.setattr(s.AsrAdapter,'version',version)
    monkeypatch.setattr(b,'selection',lambda:lock)
    from meettrace_data import manifest
    monkeypatch.setattr(manifest,'REPOSITORY',tmp_path)
    output=tmp_path/'portable-bundle';b.export_bundle(output,context())
    return output,lock,assets


def test_export_portable_after_original_inputs_are_removed(portable,tmp_path):
    import shutil
    root,lock,assets=portable
    shutil.rmtree(assets)
    for spec in lock['provenance_documents'].values():(tmp_path/spec['path']).unlink()
    assert b.validate(root,context())['asr_version']==policy.ASR_VERSION
    pre=b.preflight(root,context())
    assert pre['cpu_metadata_only'] and pre['tensor_metadata']['asr/model.safetensors']['elements']==6
    assert b.file_inventory(root,set(lock['files'])|{'bundle.json'})==set(lock['files'])|{'bundle.json'}


@pytest.mark.parametrize('attack',['missing','extra','empty-directory','modified','provenance','traversal'])
def test_bundle_exact_inventory_hash_and_schema_reject(portable,attack):
    root,_,_=portable
    if attack=='missing':(root/'asr/config.json').unlink()
    if attack=='extra':(root/'optimizer.safetensors').write_bytes(b'not-training-state')
    if attack=='empty-directory':(root/'training').mkdir()
    if attack=='modified':(root/'asr/config.json').write_text('{"changed":true}')
    if attack in ('provenance','traversal'):
        path=root/'bundle.json';value=json.loads(path.read_text())
        if attack=='provenance':value['export_provenance']['code_stamp']['working_tree_dirty']='false'
        else:value['files']['../escaped']={'bytes':0,'sha256':'0'*64}
        path.write_text(json.dumps(value))
    with pytest.raises(DataError):b.validate(root,context())


@pytest.mark.parametrize('name',['.','../one','/absolute','A\\B','a//b','C:drive'])
def test_internal_bundle_paths_are_not_portable_traversal(name):
    with pytest.raises(DataError):b.relative_name(name)


def test_cpu_preflight_blocks_torch_transformers_experiments_and_old_assets(portable,monkeypatch):
    import builtins,sys
    root,_,_=portable;original_import=builtins.__import__;original_open=Path.open
    def guarded_import(name,*args,**kwargs):
        forbidden=('meettrace_whisper_finetune','meettrace_robust_alignment','meettrace_alignment_audit',
                   'meettrace_source_alignment','meettrace_ft_alignment')
        if name.split('.')[0] in ('torch','transformers') or 'experiment' in name or name.startswith(forbidden):
            raise AssertionError('forbidden production import: '+name)
        return original_import(name,*args,**kwargs)
    def guarded_open(path,*args,**kwargs):
        if '/Dataset/' in path.as_posix() or '/experiments/' in path.as_posix():
            raise AssertionError('forbidden historical asset read')
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',guarded_import);monkeypatch.setattr(Path,'open',guarded_open)
    before=set(sys.modules);b.preflight(root,context())
    assert not any(x.startswith(('torch','transformers')) for x in set(sys.modules)-before)


@pytest.mark.parametrize('case',['shape','dtype','name','nonfinite'])
def test_cpu_tensor_metadata_and_finite_scan_are_actual(tmp_path,case):
    path=tmp_path/'tensor.safetensors';values={'matrix':np.ones((2,3),dtype=np.float32)}
    expected={'matrix':{'dtype':'F32','shape':[2,3]}}
    if case=='shape':values['matrix']=np.ones((3,2),dtype=np.float32)
    if case=='dtype':values['matrix']=np.ones((2,3),dtype=np.float64)
    if case=='name':values={'other':values['matrix']}
    if case=='nonfinite':values['matrix'][0,0]=np.inf
    save_file(values,path)
    with pytest.raises(DataError):b.inspect_tensors(path,expected,context())


def test_lease_busy_and_cancel_do_not_reclaim_owner(tmp_path):
    directory=tmp_path/'shared';ctx=context()
    with life.gpu_lease(ctx,directory):
        original=(directory/'cuda0.lock').read_bytes()
        with pytest.raises(life.Busy):
            with life.gpu_lease(context(),directory):pass
        cancelled=context();cancelled.stop.set()
        with pytest.raises(Cancelled):
            with life.gpu_lease(cancelled,directory):pass
        assert (directory/'cuda0.lock').read_bytes()==original
    assert not (directory/'cuda0.lock').exists()


def test_lease_exit_does_not_close_reused_external_descriptor(tmp_path):
    source=tmp_path/'body-data';source.write_bytes(b'original fixture bytes')
    with life.gpu_lease(context(),tmp_path/'shared'):
        outsider=source.open('rb')
        descriptor=outsider.fileno()
    assert os.fstat(descriptor).st_size==len(b'original fixture bytes')
    assert outsider.read()==b'original fixture bytes';outsider.close()


@pytest.mark.parametrize('failure',['fdopen','write','fsync'])
def test_lease_controlled_creation_failure_removes_own_inode_only(tmp_path,monkeypatch,failure):
    directory=tmp_path/'lease';directory.mkdir();fdopen=life.os.fdopen
    def bad_fdopen(*args,**kwargs):raise OSError('fixture fdopen failure')
    def bad_write(value,stream,*args,**kwargs):stream.write('{half');raise OSError('fixture partial write')
    if failure=='fdopen':monkeypatch.setattr(life.os,'fdopen',bad_fdopen)
    if failure=='write':monkeypatch.setattr(life.json,'dump',bad_write)
    if failure=='fsync':monkeypatch.setattr(life.os,'fsync',lambda fd:(_ for _ in ()).throw(OSError('fixture fsync failure')))
    with pytest.raises(OSError):
        with life.gpu_lease(context(),directory):pass
    assert not (directory/'cuda0.lock').exists()


def test_replaced_lease_token_belongs_to_someone_else(tmp_path):
    directory=tmp_path/'lease'
    with life.gpu_lease(context(),directory):
        path=directory/'cuda0.lock';path.write_text(json.dumps({'pid':os.getpid(),'token':'another-invocation'}))
    assert path.exists() and json.loads(path.read_text())['token']=='another-invocation'


def test_supplied_pipeline_deadline_is_never_extended():
    ctx=Context(threading.Event(),time.monotonic()+.25)
    assert life.bounded_context(ctx).deadline==ctx.deadline
    for value in (0,-1,True,float('inf'),float('nan'),21601):
        with pytest.raises(DataError):life.deadline_context(threading.Event(),value)


def factories(trace,*,text='A 123',asr_action=None,alignment_action=None):
    from meettrace_asr.config import Config
    class Whisper:
        def __init__(self,*args):trace.append('asr-load');self.config=Config();self.model=object()
        def infer(self,path,ctx,progress=None):
            trace.append('asr-forward')
            if asr_action is not None:asr_action(ctx)
            audio=s.inspect_audio(path)
            self.last_prediction={**audio,'text':text,'chunks':[{'start_sample':0,'end_sample':audio['samples'],
                'text':text,'generation':{'raw_token_ids':[50258,17,50257]}}]}
            return self.last_prediction
        def environment(self):return {'cuda_peak_allocated_bytes':128,'synthetic':True}
        def close(self):trace.append('asr-close');self.model=None;return {'cuda_allocated_bytes_after_close':0}
    class Robust:
        def __init__(self,*args):trace.append('alignment-load');self.vocab={'<pad>':0,'A':1,'|':2};self.model=object()
        def emissions(self,path,samples,ctx,progress=None):
            trace.append('alignment-forward')
            if alignment_action is not None:alignment_action(ctx)
            count=max(0,(samples-400)//320+1);values=np.full((count,3),.005,dtype=np.float32);values[:,1]=.99
            self.last_emissions=(np.log(values),199.5+320*np.arange(count))
            return *self.last_emissions,{'windows':[]}
        def environment(self):return {'cuda_peak_allocated_bytes':256,'synthetic':True}
        def close(self):trace.append('alignment-close');self.model=None;return {'cuda_allocated_bytes_after_close':0}
    return {'asr':Whisper,'alignment':Robust}


def assembly(portable,tmp_path,trace,**kwargs):
    root,_,_=portable
    return s.Assembly(root,context(),lease_dir=tmp_path/'deployment-lock',_factories=factories(trace,**kwargs))


def test_actual_adapters_sequential_residency_word_identity_partial_failure_and_repeat(portable,tmp_path):
    trace=[];rec=pcm(tmp_path/'generic.wav');engine=assembly(portable,tmp_path,trace)
    first=engine.infer(rec,context(),revision=7)
    assert trace==['asr-load','asr-forward','asr-close','alignment-load','alignment-forward','alignment-close']
    assert first.recognition.model_version==policy.ASR_VERSION and first.timeline.alignment_version==engine.alignment.version
    assert first.timeline.transcript_revision==7
    assert [(w.word_id,w.text) for w in first.timeline.words]==[('asr-000000','A'),('asr-000001','123')]
    assert first.timeline.words[0].alignment_status=='aligned'
    assert first.timeline.words[1].alignment_status=='failed' and first.timeline.words[1].start_sec is None and first.timeline.words[1].end_sec is None
    assert first.alignment_diagnostics['words'][1]['reasons']==['unsupported_word']
    speech=s.full_speech(rec)
    recognition=engine.asr(rec,speech,context());timeline=engine.alignment(rec,speech,recognition,7,context())
    assert recognition==first.recognition and timeline==first.timeline
    assert first.environments['asr']['cuda_allocated_bytes_after_close']==0
    assert not (tmp_path/'deployment-lock/cuda0.lock').exists()


@pytest.mark.parametrize('case',['speech-id','speech-duration','speech-schema','revision-zero','revision-bool'])
def test_bad_contracts_rejected_before_any_model_factory(portable,tmp_path,case):
    trace=[];rec=pcm(tmp_path/'generic.wav');engine=assembly(portable,tmp_path,trace);speech=s.full_speech(rec)
    revision=1
    if case=='speech-id':speech.meeting_id='another-meeting'
    if case=='speech-duration':speech.duration_sec=.2
    if case=='speech-schema':speech=NS(meeting_id=rec.meeting_id,duration_sec=rec.duration_sec)
    if case=='revision-zero':revision=0
    if case=='revision-bool':revision=True
    with pytest.raises(DataError):engine.infer(rec,context(),speech=speech,revision=revision)
    assert not trace


@pytest.mark.parametrize('samples,text,expected_count',[(1,'A 123',2),(399,'A',1),(400,'A',1),(1600,'',0)])
def test_short_rf_boundary_and_empty_recognition_no_robust_model(portable,tmp_path,samples,text,expected_count):
    trace=[];rec=pcm(tmp_path/'edge.wav',samples);engine=assembly(portable,tmp_path,trace,text=text)
    result=engine.infer(rec,context())
    assert len(result.timeline.words)==expected_count
    if samples<400 or not text:
        assert 'alignment-load' not in trace
        assert all(w.start_sec is None and w.end_sec is None for w in result.timeline.words)
    else:assert 'alignment-load' in trace


@pytest.mark.parametrize('case',['text','words','states'])
def test_external_recognition_limits_before_robust_factory(portable,tmp_path,case):
    trace=[];rec=pcm(tmp_path/'audio.wav');engine=assembly(portable,tmp_path,trace)
    if case=='text':words=[RecognizedWord(word_id=f'w{i}',text='9'*100000) for i in range(21)]
    elif case=='words':words=[RecognizedWord(word_id=f'w{i}',text='9') for i in range(50001)]
    else:words=[RecognizedWord(word_id='w0',text='A'*50001)]
    recognition=Recognition(meeting_id=rec.meeting_id,duration_sec=rec.duration_sec,model_version=policy.ASR_VERSION,words=words)
    with pytest.raises(s.ResourceLimit):engine.align(rec,s.full_speech(rec),recognition,1,context())
    assert not trace and not (tmp_path/'deployment-lock/cuda0.lock').exists()


@pytest.mark.parametrize('case',['bad-wave','channels','truncated','hash'])
def test_audio_preflight_rejects_before_factory(portable,tmp_path,case):
    trace=[];path=tmp_path/'input.wav';rec=pcm(path);engine=assembly(portable,tmp_path,trace)
    if case=='bad-wave':path.write_bytes(b'original not-a-wave fixture')
    if case=='channels':
        with wave.open(str(path),'wb') as handle:
            handle.setparams((2,2,16000,0,'NONE',''));handle.writeframes(b'\0'*6400)
    if case=='truncated':path.write_bytes(path.read_bytes()[:-2])
    if case=='hash':rec.normalized_sha256='0'*64
    with pytest.raises((DataError,wave.Error,EOFError)):engine.infer(rec,context())
    assert not trace


def test_running_source_drift_rejected_after_asr_before_robust(portable,tmp_path,monkeypatch):
    trace=[];rec=pcm(tmp_path/'source-drift.wav')
    def drift(ctx):monkeypatch.setattr(policy,'sources',lambda:{'changed-source.py':'f'*64})
    engine=assembly(portable,tmp_path,trace,asr_action=drift)
    with pytest.raises(DataError):engine.infer(rec,context())
    assert trace==['asr-load','asr-forward','asr-close']
    assert not (tmp_path/'deployment-lock/cuda0.lock').exists()


def test_cancellation_scrubs_activation_traceback_and_closes_owned_model(portable,tmp_path):
    class Activation:pass
    references=[];trace=[];rec=pcm(tmp_path/'cancel.wav')
    def cancel(ctx):
        activation=Activation();references.append(weakref.ref(activation));ctx.stop.set();ctx.check()
    engine=assembly(portable,tmp_path,trace,asr_action=cancel)
    with pytest.raises(Cancelled) as caught:engine.infer(rec,context())
    assert trace==['asr-load','asr-forward','asr-close']
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert all(ref() is None for ref in references)
    assert caught.value.resource_after_close['cuda_allocated_bytes_after_close']==0
    assert not (tmp_path/'deployment-lock/cuda0.lock').exists()


def test_thread_and_reentrant_calls_share_one_lease(portable,tmp_path):
    entered=threading.Event();release=threading.Event();trace=[];rec=pcm(tmp_path/'shared.wav');errors=[]
    def hold(ctx):entered.set();release.wait(5);ctx.check()
    engine=assembly(portable,tmp_path,trace,asr_action=hold)
    def worker():
        try:engine.infer(rec,context())
        except BaseException as exc:errors.append(type(exc).__name__)
    thread=threading.Thread(target=worker);thread.start();assert entered.wait(5)
    with pytest.raises(life.Busy):engine.infer(rec,context())
    release.set();thread.join(5)
    assert not thread.is_alive() and not errors
    assert trace.count('asr-load')==1 and not (tmp_path/'deployment-lock/cuda0.lock').exists()


def test_constructor_half_failure_scrubs_model_and_activation_before_rethrow(portable,tmp_path,monkeypatch):
    import sys
    class Owned:pass
    references=[];closes=[]
    torch=NS(float16='fp16',cuda=NS(reset_peak_memory_stats=lambda _:None,empty_cache=lambda:closes.append('empty'),
        memory_allocated=lambda _:sum(ref() is not None for ref in references),memory_reserved=lambda _:0))
    monkeypatch.setattr(rt,'prepare_torch',lambda ctx:torch)
    class Model(Owned):
        def to(self,*args):
            activation=Owned();references.append(weakref.ref(activation));raise RuntimeError('private activation frame fixture')
    def load(*args,**kwargs):
        model=Model();references.append(weakref.ref(model))
        return model,{k:[] for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')}
    processor=NS(tokenizer=NS(set_prefix_tokens=lambda **kwargs:None,encode=lambda *args,**kwargs:[50258,50259,50359,50257]))
    monkeypatch.setitem(sys.modules,'transformers',NS(WhisperProcessor=NS(from_pretrained=lambda *args,**kwargs:processor),
        WhisperForConditionalGeneration=NS(from_pretrained=load),StoppingCriteria=object,StoppingCriteriaList=list))
    engine=s.Assembly(portable[0],context(),lease_dir=tmp_path/'lease',
        _factories={'asr':rt.WhisperRuntime})
    with pytest.raises(life.InferenceFailure) as caught:engine._stage('asr',lambda runtime:None,context())
    assert closes==['empty'] and all(ref() is None for ref in references)
    assert caught.value.resource_after_close=={'cuda_allocated_bytes_after_close':0,'cuda_reserved_bytes_after_close':0}
    assert caught.value.stage=='Whisper loading' and caught.value.cause_type=='RuntimeError'
    assert 'private activation' not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None


def test_exact_output_budget_counts_pretty_json_summary_and_npz_header(portable,tmp_path,monkeypatch):
    trace=[];rec=pcm(tmp_path/'published.wav');engine=assembly(portable,tmp_path,trace);result=engine.infer(rec,context());stamp=policy.code_stamp()
    first=tmp_path/'first';first.mkdir();cli.publish_result(first,result,rec,engine.manifest,context(),stamp,True)
    total=sum(p.stat().st_size for p in first.iterdir());largest=max(p.stat().st_size for p in first.glob('*.json'))
    compact=max(len(json.dumps(json.loads(p.read_text()),ensure_ascii=False).encode()) for p in first.glob('*.json'))
    assert largest>compact and (first/'alignment.emissions.npz').stat().st_size>sum(x.nbytes for x in result.emissions)
    second=tmp_path/'second';second.mkdir();monkeypatch.setattr(cli,'POLICY',{**policy.POLICY,'max_output_bytes':total-1})
    with pytest.raises(s.ResourceLimit):cli.publish_result(second,result,rec,engine.manifest,context(),stamp,True)
    assert not list(second.iterdir())
    monkeypatch.setattr(cli,'POLICY',{**policy.POLICY,'max_json_bytes':(largest+compact)//2})
    with pytest.raises(s.ResourceLimit):cli.publish_result(second,result,rec,engine.manifest,context(),stamp,True)
    assert not list(second.iterdir())
    third=tmp_path/'third';third.mkdir();monkeypatch.setattr(cli,'POLICY',{**policy.POLICY,'max_output_bytes':total})
    cli.publish_result(third,result,rec,engine.manifest,context(),stamp,True)
    assert sum(p.stat().st_size for p in third.iterdir())==total


@pytest.mark.parametrize('cancel',[False,True])
def test_actual_cli_success_last_and_cancel_during_publication(portable,tmp_path,monkeypatch,cancel):
    trace=[];audio=tmp_path/'cli.wav';pcm(audio);root=portable[0];captured={};actual=s.Assembly;writer=cli.write_json
    def create(bundle,ctx,**kwargs):captured['context']=ctx;return actual(bundle,ctx,lease_dir=tmp_path/'lease',_factories=factories(trace))
    def write(path,value):
        writer(path,value)
        if cancel and Path(path).name=='recognition.json':captured['context'].stop.set()
    monkeypatch.setattr(cli,'Assembly',create);monkeypatch.setattr(cli,'write_json',write)
    monkeypatch.setattr(cli,'dataset_path',lambda value:tmp_path/value)
    code=cli.main(['infer','--bundle',str(root),'--audio',str(audio),'--meeting-id','synthetic-independent-user-input','--output','run','--save-emissions'])
    out=tmp_path/'run'
    if cancel:
        assert code==130 and not (out/'run-summary.json').exists() and (out/'failure.json').exists()
    else:
        assert code==0;summary=json.loads((out/'run-summary.json').read_text())
        assert summary['recording']['meeting_id']=='synthetic-independent-user-input' and summary['failed_words']==1
        assert all(digest(out/name)==sha for name,sha in summary['files_sha256'].items())
        assert cli.main(['infer','--bundle',str(root),'--audio',str(audio),'--meeting-id','fixture','--output','run'])==1
        assert json.loads((out/'run-summary.json').read_text())==summary


def test_no_git_or_unrelated_document_head_does_not_block_portable_runtime(portable,tmp_path,monkeypatch):
    rec=pcm(tmp_path/'portable-no-git.wav');trace=[];engine=assembly(portable,tmp_path,trace)
    monkeypatch.setattr(policy.subprocess,'check_output',lambda *args,**kwargs:(_ for _ in ()).throw(FileNotFoundError('no git distribution fixture')))
    assert policy.code_stamp()['code_sha'] is None
    assert len(engine.infer(rec,context()).timeline.words)==2
    monkeypatch.setattr(policy.subprocess,'check_output',lambda command,**kwargs:('b'*40+'\n') if command[1]=='rev-parse' else ' M unrelated-document.md\n')
    stamp=policy.code_stamp();assert stamp['code_sha']=='b'*40 and stamp['working_tree_dirty'] is True
    assert len(engine.infer(rec,context()).timeline.words)==2


def test_lease_default_and_absolute_custom_directory_are_cwd_independent(tmp_path,monkeypatch):
    first=tmp_path/'first';second=tmp_path/'second';first.mkdir();second.mkdir()
    monkeypatch.delenv('MEETTRACE_GPU_LEASE_DIRECTORY',raising=False)
    monkeypatch.chdir(first);default=life.lease_directory()
    monkeypatch.chdir(second);assert life.lease_directory()==default
    monkeypatch.setenv('MEETTRACE_GPU_LEASE_DIRECTORY',str(tmp_path/'deployment-shared'))
    assert life.lease_directory()==tmp_path/'deployment-shared'
    monkeypatch.setenv('MEETTRACE_GPU_LEASE_DIRECTORY','relative-is-not-shared')
    with pytest.raises(DataError):life.lease_directory()


def test_actual_lease_is_exclusive_across_processes(tmp_path):
    import subprocess,sys
    script="""import threading,time,sys
from meettrace_backend.pipeline.contracts import Context
from meettrace_inference.lifecycle import gpu_lease,Busy
try:
 with gpu_lease(Context(threading.Event(),time.monotonic()+10),sys.argv[1]):raise AssertionError('second process acquired owned lease')
except Busy:print('busy')
"""
    env=dict(os.environ,PYTHONPATH=os.pathsep.join(sys.path))
    with life.gpu_lease(context(),tmp_path/'lease'):
        result=subprocess.run([sys.executable,'-c',script,str(tmp_path/'lease')],env=env,capture_output=True,text=True,timeout=15)
        assert result.returncode==0 and result.stdout.strip()=='busy'
    assert not (tmp_path/'lease/cuda0.lock').exists()


def test_busy_attempt_does_not_hash_model_payload_or_call_factory(portable,tmp_path,monkeypatch):
    trace=[];rec=pcm(tmp_path/'busy.wav');engine=assembly(portable,tmp_path,trace)
    monkeypatch.setattr(s,'validate',lambda *args:(_ for _ in ()).throw(AssertionError('busy must precede payload hash')))
    with life.gpu_lease(context(),tmp_path/'deployment-lock'):
        with pytest.raises(life.Busy):engine.infer(rec,context())
    assert not trace


def test_export_success_manifest_is_last_and_cancel_before_publish_is_not_success(portable,tmp_path,monkeypatch):
    root,_,_=portable;validate_payload=b.validate_payload;writer=b.write_json;seen=[];ctx=context()
    def checked(root,manifest,context,**kwargs):
        assert not (Path(root)/'bundle.json').exists()
        result=validate_payload(root,manifest,context,**kwargs);seen.append('fully-validated')
        return result
    def write(path,value):
        if Path(path).name=='bundle.json':assert seen==['fully-validated'];seen.append('published')
        writer(path,value)
    monkeypatch.setattr(b,'validate_payload',checked);monkeypatch.setattr(b,'write_json',write)
    b.export_bundle(tmp_path/'complete-export',ctx)
    assert seen==['fully-validated','published']
    def cancelled(root,manifest,context,**kwargs):
        validate_payload(root,manifest,context,**kwargs);context.stop.set()
    monkeypatch.setattr(b,'validate_payload',cancelled)
    with pytest.raises(Cancelled):b.export_bundle(tmp_path/'cancelled-export',context())
    assert not (tmp_path/'cancelled-export/bundle.json').exists()
    assert (tmp_path/'cancelled-export/export-failure.json').exists()


@pytest.mark.parametrize('key',['missing_keys','unexpected_keys','mismatched_keys','error_msgs'])
def test_strict_loading_rejects_any_nonempty_or_absent_list(key):
    value={k:[] for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')}
    rt.strict_loading(value);bad=copy.deepcopy(value);bad[key]=['fixture-unloaded-tensor']
    with pytest.raises(DataError):rt.strict_loading(bad)
    del value[key]
    with pytest.raises(DataError):rt.strict_loading(value)


def test_export_cancel_during_copy_keeps_partial_bytes_without_success_manifest(portable,tmp_path,monkeypatch):
    root,_,assets=portable;output=tmp_path/'partial-copy';ctx=context();original_open=Path.open;reads=[]
    class Reader:
        def __init__(self,stream):self.stream=stream
        def __enter__(self):return self
        def __exit__(self,*args):self.stream.close()
        def read(self,n=-1):
            value=self.stream.read(n)
            if (output/'asr/tokenizer.json').exists():
                reads.append(len(value))
                if len(reads)==2:ctx.stop.set()
            return value
    def opened(path,*args,**kwargs):
        stream=original_open(path,*args,**kwargs)
        return Reader(stream) if path==assets/'asr/tokenizer.json' and args and args[0]=='rb' else stream
    monkeypatch.setattr(Path,'open',opened)
    with pytest.raises(Cancelled):b.export_bundle(output,ctx)
    assert 0<(output/'asr/tokenizer.json').stat().st_size<(assets/'asr/tokenizer.json').stat().st_size
    assert not (output/'bundle.json').exists() and (output/'export-failure.json').exists()


def test_fresh_cuda_initialization_precedes_peak_reset_and_loading(portable,monkeypatch):
    import sys
    trace=[]
    cuda=NS(is_available=lambda:True,init=lambda:trace.append('init'),set_device=lambda device:trace.append(('device',device)),
        reset_peak_memory_stats=lambda device:trace.append(('reset',device)),empty_cache=lambda:None,
        memory_allocated=lambda _:0,memory_reserved=lambda _:0)
    torch=NS(cuda=cuda,float16='fp16',manual_seed=lambda _:None,use_deterministic_algorithms=lambda _:None,
        backends=NS(cuda=NS(matmul=NS(allow_tf32=True)),cudnn=NS(allow_tf32=True)))
    monkeypatch.setitem(sys.modules,'torch',torch)
    monkeypatch.setattr(rt.importlib.metadata,'version',lambda package:rt.VERSIONS[package])
    monkeypatch.delenv('CUBLAS_WORKSPACE_CONFIG',raising=False)
    def load(*args,**kwargs):
        trace.append('load');raise OSError('original synthetic loader failure')
    processor=NS(tokenizer=NS(set_prefix_tokens=lambda **kwargs:None,encode=lambda *a,**k:[50258,50259,50359,50257]))
    monkeypatch.setitem(sys.modules,'transformers',NS(WhisperProcessor=NS(from_pretrained=lambda *a,**k:processor),
        WhisperForConditionalGeneration=NS(from_pretrained=load),StoppingCriteria=object,StoppingCriteriaList=list))
    with pytest.raises(life.InferenceFailure) as caught:rt.WhisperRuntime(portable[0],{},context())
    assert trace==['init',('device',0),('reset',0),'load']
    assert caught.value.cause_type=='OSError' and caught.value.resource_after_close['cuda_allocated_bytes_after_close']==0


def test_sanitized_failure_copies_only_primitive_safe_attributes():
    class Owned:pass
    model=Owned();ref=weakref.ref(model)
    exc=RuntimeError('private text')
    exc.stage=model;exc.cause_type=model
    exc.resource_after_close={'cuda_allocated_bytes_after_close':model,'cuda_reserved_bytes_after_close':False,'unknown':model}
    failure=life.scrub_failure(exc,'asr')
    del exc,model
    assert ref() is None
    assert failure.stage=='asr' and failure.cause_type=='RuntimeError' and failure.resource_after_close=={}
    exc=RuntimeError();resources={'cuda_allocated_bytes_after_close':0,'cuda_reserved_bytes_after_close':123}
    exc.resource_after_close=resources
    failure=life.scrub_failure(exc,'alignment')
    resources['cuda_allocated_bytes_after_close']=999
    assert failure.resource_after_close=={'cuda_allocated_bytes_after_close':0,'cuda_reserved_bytes_after_close':123}
