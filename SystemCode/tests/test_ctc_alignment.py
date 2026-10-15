"""Original PCM/logits and exhaustive path oracle. No AMI, model, torch or GPU."""
import itertools
import json
import math
from pathlib import Path
import threading
import time
import wave
import numpy as np
import pytest
from meettrace_asr.config import canonical_hash
from meettrace_backend.pipeline.contracts import Cancelled, Context, Recognition, RecognizedWord, Recording
from meettrace_contracts import SpeechIntervals, WordTimeline
from meettrace_data.io import DataError, digest
from meettrace_alignment import ctc
from meettrace_alignment.config import POLICY, LOCK, identity
from meettrace_alignment.runtime import CtcAlignmentService, acoustic_windows, geometry, owned_frames


def context():
    return Context(threading.Event(), time.monotonic()+30)


def collapse(path):
    return tuple(v for i,v in enumerate(path) if v and (i == 0 or v != path[i-1]))


def oracle(p, labels):
    # Enumerates actual acoustic-label paths, independent of state-DP structure.
    scores = [sum(float(p[t,label]) for t,label in enumerate(path))
              for path in itertools.product(range(p.shape[1]), repeat=len(p)) if collapse(path) == tuple(labels)]
    return max(scores) if scores else None


def peaked(sequence, size=4):
    p = np.full((len(sequence),size),0.01/(size-1))
    for i,label in enumerate(sequence):
        p[i,label] = 0.99
    return np.log(p)


@pytest.mark.parametrize('labels,frames', [([],0),([],4),([1],1),([1],4),([1,1],2),([1,1],5),([1,2],5),([2,1,2],6)])
@pytest.mark.parametrize('block',[1,2,3,512])
def test_viterbi_exhaustive_oracle(labels,frames,block):
    rng = np.random.default_rng(831+frames)
    probabilities = rng.random((frames,3))+.05
    probabilities /= probabilities.sum(axis=1,keepdims=True)
    p = np.log(probabilities)
    spans, score, resources = ctc.viterbi(p,np.asarray(labels,dtype=np.int64),context(),block=block)
    best = oracle(p,labels)
    assert resources['frame_state_cells'] == frames*(2*len(labels)+1)
    if best is None:
        assert spans is None and score is None
    else:
        assert score == pytest.approx(best,abs=1e-12)
        path = [0]*frames
        for label,span in zip(labels,spans):
            for t in range(span['first'],span['last']+1):
                path[t] = label
        assert collapse(path) == tuple(labels)
        assert sum(p[t,label] for t,label in enumerate(path)) == pytest.approx(best,abs=1e-12)


def test_stable_ties_repeats_and_long_float64():
    p = np.full((6,3),-math.log(3),dtype=np.float64)
    results = [ctc.viterbi(p,np.array([1,1]),context(),block=b) for b in (1,2,512)]
    assert results[0][:2] == results[1][:2] == results[2][:2]
    assert [s['first'] for s in results[0][0]] == [0,2]
    spans, score, _ = ctc.viterbi(np.tile(np.log([.99,.01]),(10001,1)),np.array([1]),context())
    assert score == pytest.approx(10000*math.log(.99)+math.log(.01),abs=1e-8)
    assert spans[0]['frames'] == 1


@pytest.mark.parametrize('word,expected',[('Hello,','HELLO'),("I’m","I'M"),("'cause","'CAUSE"),('...',''),('123',''),('a2',''),('one-two',''),('café',''),('ab😀cd',''),('😀hello','')])
def test_whole_word_normalization(word,expected):
    assert ctc.normalize_word(word) == (expected or None)


def test_target_budget_before_large_arrays_or_gpu(monkeypatch):
    monkeypatch.setitem(POLICY,'max_states',5)
    word = RecognizedWord(word_id='x',text='AAAA')
    with pytest.raises(DataError,match='target state'):
        ctc.targets([word],{'A':1,'|':2})
    with pytest.raises(DataError,match='budget'):
        ctc.budget(1000000,99999,512)
    monkeypatch.setitem(POLICY,'max_dp_bytes',1)
    with pytest.raises(DataError,match='budget'):
        ctc.budget(10,3,512)


@pytest.mark.parametrize('p,labels',[(np.array([[float('nan'),0.]]),[1]),(np.array([[0.,0.]]),[1]),(np.array([[-1.,-1.]]),[0]),(np.zeros((1,1)),[1])])
def test_bad_logits(p,labels):
    with pytest.raises(DataError,match='invalid'):
        ctc.viterbi(p,np.array(labels),context())


def inputs(tmp_path,sequence=('A','A'),frames=3,samples=None,duration=None):
    samples = samples if samples is not None else 400+320*(frames-1)
    path = tmp_path/'original.wav'
    with wave.open(str(path),'wb') as audio:
        audio.setparams((1,2,16000,0,'NONE','not compressed'))
        audio.writeframes(np.arange(samples,dtype='<i2').tobytes())
    rec = Recording(meeting_id='original',duration_sec=duration or samples/16000,
        normalized_path=path,normalized_sha256=digest(path),normalized_samples=samples)
    recognition = Recognition(meeting_id='original',duration_sec=rec.duration_sec,model_version='native-test',
        words=[RecognizedWord(word_id=f'stable-{i}',text=t) for i,t in enumerate(sequence)])
    speech = SpeechIntervals(meeting_id='original',duration_sec=rec.duration_sec,model_version='unused',intervals=[])
    return rec,speech,recognition


class Stub:
    vocab = {'A':1,'B':2,'|':3}
    def __init__(self,p=None):
        self.p = p if p is not None else peaked([1,3,1])
        self.calls = 0
    def emissions(self,path,samples,context,progress=None):
        self.calls += 1
        context.check()
        return self.p,199.5+np.arange(len(self.p))*320,{'windows':[]}


def test_service_id_text_revision_version_and_exact_seconds(tmp_path):
    rec,speech,recognition = inputs(tmp_path,sequence=('A,','...','A'))
    service = CtcAlignmentService(Stub(),'native-test')
    result = service(rec,speech,recognition,7,context())
    assert result.transcript_revision == 7 and result.model_version == recognition.model_version
    assert result.duration_sec == rec.duration_sec and result.alignment_version == service.version
    assert [(w.word_id,w.text) for w in result.words] == [(w.word_id,w.text) for w in recognition.words]
    assert [w.alignment_status for w in result.words] == ['aligned','failed','aligned']
    assert result.words[0].start_sec == 39.5/16000
    assert result.words[2].end_sec == 999.5/16000
    assert result.words[1].start_sec is None and result.words[1].end_sec is None
    assert WordTimeline.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize('field,value',[('normalized_sha256','0'*64),('normalized_samples',1111),('duration_sec',1.0)])
def test_wrong_pcm_identity_rejected(tmp_path,field,value):
    rec,speech,recognition = inputs(tmp_path)
    rec = rec.model_copy(update={field:value})
    if field == 'duration_sec':
        speech = speech.model_copy(update={field:value})
        recognition = recognition.model_copy(update={field:value})
    stub = Stub()
    with pytest.raises(DataError,match='PCM identity'):
        CtcAlignmentService(stub,'native-test')(rec,speech,recognition,1,context())
    assert stub.calls == 0


def test_empty_short_oov_and_no_possible_path(tmp_path):
    rec,speech,recognition = inputs(tmp_path,sequence=(),frames=0,samples=1,duration=.00001)
    stub = Stub(np.empty((0,4)))
    service = CtcAlignmentService(stub,'native-test')
    assert service(rec,speech,recognition,1,context()).words == [] and stub.calls == 0
    recognition = recognition.model_copy(update={'words':[RecognizedWord(word_id='a',text='A')]})
    result = service(rec,speech,recognition,1,context())
    assert result.words[0].alignment_status == 'failed'
    assert service.last_diagnostics['words'][0]['reasons'] == ['no_ctc_path']


def test_quality_rejects_unsupported_silence_long_and_gaps(tmp_path):
    words = [RecognizedWord(word_id='x',text='AB'),RecognizedWord(word_id='y',text='A2')]
    p = peaked([1]+[0]*30+[2])
    details,_ = ctc.candidates(words,Stub.vocab,p,199.5+np.arange(len(p))*320,2.0,context())
    assert 'long_internal_blank' in details[0]['reasons']
    assert details[1]['reasons'] == ['unsupported_word']
    details,_ = ctc.candidates(words[:1],Stub.vocab,peaked([0]*5),199.5+np.arange(5)*320,1.0,context())
    assert 'low_character_posterior' in details[0]['reasons']
    p = peaked([1]*110+[2])
    details,_ = ctc.candidates(words[:1],Stub.vocab,p,199.5+np.arange(len(p))*320,3.0,context())
    assert 'long_word_span' in details[0]['reasons'] and 'long_character_occupancy' in details[0]['reasons']


def test_bad_version_revision_cancellation_and_mutation(tmp_path):
    rec,speech,recognition = inputs(tmp_path)
    service = CtcAlignmentService(Stub(),'different')
    with pytest.raises(DataError,match='identity/version'):
        service(rec,speech,recognition,1,context())
    service = CtcAlignmentService(Stub(),'native-test')
    for revision in (0,True,1.0):
        with pytest.raises(DataError,match='revision'):
            service(rec,speech,recognition,revision,context())
    ctx = context(); ctx.stop.set()
    with pytest.raises(Cancelled):
        service(rec,speech,recognition,1,ctx)
    class Mutating(Stub):
        def emissions(self,path,*args):
            result = super().emissions(path,*args)
            with Path(path).open('ab') as out:
                out.write(b'changed')
            return result
    service = CtcAlignmentService(Mutating(),'native-test')
    with pytest.raises(DataError,match='changed during'):
        service(rec,speech,recognition,1,context())
    assert service.last_diagnostics is None


def test_cancel_during_dp_recompute_and_before_service_return(tmp_path):
    class Counting:
        count = 0
        def check(self):
            self.count += 1
            if self.count == 12:
                raise Cancelled()
    with pytest.raises(Cancelled):
        ctc.viterbi(peaked([0,1]*100),np.array([1]*10),Counting(),block=16)
    rec,speech,recognition = inputs(tmp_path)
    ctx = context()
    class Stopping(Stub):
        def emissions(self,*args):
            value = super().emissions(*args)
            ctx.stop.set()
            return value
    with pytest.raises(Cancelled):
        CtcAlignmentService(Stopping(),'native-test')(rec,speech,recognition,1,ctx)


@pytest.mark.parametrize('samples',[1,399,400,416000,416001,480000,832000,832123,16000*3600])
def test_overlap_ownership_rf_grid_and_no_time_stretch(samples):
    grid = []
    for start,end,lo,hi in acoustic_windows(samples):
        assert start%320 == 0 and end-start <= 480000
        centers,keep = owned_frames(start,end,lo,hi)
        grid.extend(centers[keep])
    expected = 199.5+np.arange(max(0,(samples-400)//320+1))*320
    assert np.array_equal(grid,expected)
    assert geometry([10,3,3,3,3,2,2],[5,2,2,2,2,2,2]) == (400,320)


def test_model_lock_identity_and_offline_import():
    assert LOCK['revision'] == '3753a16ee0fc3ab174ea2fb3396135ae148440a6'
    assert LOCK['files']['model.safetensors']['bytes'] == 377607904
    assert identity() == canonical_hash({'policy':POLICY,'model_lock':LOCK})


def test_unsupported_and_budget_rejected_before_emissions(tmp_path,monkeypatch):
    rec,speech,recognition = inputs(tmp_path,sequence=('AAAA',))
    stub = Stub()
    monkeypatch.setitem(POLICY,'max_states',5)
    with pytest.raises(DataError,match='target state'):
        CtcAlignmentService(stub,'native-test')(rec,speech,recognition,1,context())
    assert stub.calls == 0


def test_invalid_runtime_frame_grid_rejected(tmp_path):
    rec,speech,recognition = inputs(tmp_path)
    class Bad(Stub):
        def emissions(self,*args):
            p,centers,meta = super().emissions(*args)
            return p,centers+1,meta
    with pytest.raises(DataError,match='frame grid'):
        CtcAlignmentService(Bad(),'native-test')(rec,speech,recognition,1,context())


@pytest.fixture
def native_fixture(tmp_path,monkeypatch):
    from meettrace_alignment import dev
    from meettrace_asr.config import Config as AsrConfig,LOCK as ASR_LOCK
    from meettrace_asr.native import POLICY as NATIVE_POLICY,identity as native_identity
    root = tmp_path/'repo'
    prepared = root/'Dataset/prepared/ami-selected-v1'
    source = root/'Dataset/runs/asr/dev-native-timestamp-seek-v1'
    module = root/'module'
    report = root/'SystemCode/experiments/whisper-small-dev-omission-audit.summary.json'
    for folder in (prepared,source,module,report.parent):
        folder.mkdir(parents=True,exist_ok=True)
    def write(path,value):
        path.write_text(json.dumps(value,indent=2)+'\n',encoding='utf8')
    config = AsrConfig()
    baseline = {'config':config.model_dump(),'config_sha256':native_identity(config),
        'legacy_config_sha256':config.identity(),'model_lock_sha256':canonical_hash(ASR_LOCK),
        'inference_policy':NATIVE_POLICY,'manifest_sha256':'manifest','corpus':{'wer':.38},'meetings':[]}
    indexes = {'audio':{'manifest_sha256':'manifest','input_policy':'audio_only_no_reference_hints','meetings':[]},
        'reference':{'manifest_sha256':'manifest','usage':'training_labels_or_scoring_only','meetings':[]}}
    for mid in ('ES2011a','ES2011b','ES2011c','ES2011d'):
        path = prepared/(mid+'.wav')
        with wave.open(str(path),'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE','not compressed'));audio.writeframes(b'\0\0'*1040)
        sha = digest(path)
        prediction = {'audio_sha256':sha,'duration_sec':.065,'samples':1040,'text':'A A',
            'chunks':[{'start_sample':0,'end_sample':1040,'text':'A A'}],
            'config_sha256':native_identity(config),'legacy_config_sha256':config.identity(),
            'model_revision':ASR_LOCK['revision'],'inference_policy':NATIVE_POLICY}
        write(source/(mid+'.prediction.json'),prediction)
        baseline['meetings'].append({'meeting_id':mid,'audio_sha256':sha,'duration_sec':.065,
            'reference_sha256':'0'*64,'prediction_sha256':canonical_hash(prediction)})
        indexes['audio']['meetings'].append({'meeting_id':mid,'series_id':'ES2011','split':'dev',
            'audio_path':'prepared/ami-selected-v1/'+mid+'.wav','audio_sha256':sha,'duration_sec':.065})
        indexes['reference']['meetings'].append({'meeting_id':mid,'series_id':'ES2011','split':'dev',
            'reference_path':'prepared/ami-selected-v1/'+mid+'.reference.json','reference_sha256':'1'*64})
    write(report,{'native_full_dev':baseline})
    write(source/'summary.json',baseline)
    for kind,name in [('audio','inference.audio-only.json'),('reference','references.index.json')]:
        write(prepared/name,indexes[kind])
    write(module/'dev.binding.json',{'native_report_file_sha256':digest(report),
        'native_run_summary_file_sha256':digest(source/'summary.json'),
        'audio_index_file_sha256':digest(prepared/'inference.audio-only.json'),
        'reference_index_file_sha256':digest(prepared/'references.index.json')})
    monkeypatch.setattr(dev,'MODULE',module)
    monkeypatch.setattr(dev,'REPOSITORY',root)
    monkeypatch.setattr(dev,'dataset_path',lambda p:root/p)
    monkeypatch.setattr(dev,'load_manifest',lambda:{})
    monkeypatch.setattr(dev,'manifest_digest',lambda _: 'manifest')
    return root,dev


def test_native_metadata_binding_never_opens_reference_body(native_fixture,monkeypatch):
    root,dev = native_fixture
    original = Path.read_text
    def guarded(path,*args,**kwargs):
        assert not str(path).endswith('.reference.json')
        assert not str(path).endswith('.scoring.json')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',guarded)
    bound,binding = dev.bind_native(context())
    assert len(bound) == 4 and binding['reference_body_accessed'] is False
    assert [w.word_id for w in bound[0].recognition.words] == ['asr-000000','asr-000001']
    assert binding['meetings'][0]['reference_canonical_sha256_expected_metadata_only'] == '0'*64
    assert set(bound[0].chunks[0]) == {'start_sample','end_sample','text'}


@pytest.mark.parametrize('changed',['prediction','audio','index','report'])
def test_native_binding_hash_failures(native_fixture,changed):
    root,dev = native_fixture
    paths = {'prediction':'Dataset/runs/asr/dev-native-timestamp-seek-v1/ES2011a.prediction.json',
        'audio':'Dataset/prepared/ami-selected-v1/ES2011a.wav',
        'index':'Dataset/prepared/ami-selected-v1/inference.audio-only.json',
        'report':'SystemCode/experiments/whisper-small-dev-omission-audit.summary.json'}
    if changed == 'prediction':
        path = root/paths[changed]
        value = json.loads(path.read_text());value['text'] = 'B B'
        path.write_text(json.dumps(value))
    else:
        with (root/paths[changed]).open('ab') as stream:
            stream.write(b' ')
    with pytest.raises(DataError):
        dev.bind_native(context())


@pytest.mark.parametrize('failure',['cancel','bad_output','source_change'])
def test_cli_partial_failure_has_no_success_summary(native_fixture,monkeypatch,failure):
    root,dev = native_fixture
    from meettrace_alignment import cli
    bound,_ = dev.bind_native(context())
    monkeypatch.setattr(cli,'dataset_path',lambda p:root/p)
    calls = 0
    class FakeRuntime(Stub):
        loading_info = {}
        effective_inference_config = POLICY['inference_config_overrides']
        torch = type('Torch',(),{'cuda':type('Cuda',(),{'get_device_name':staticmethod(lambda _: 'synthetic')}),
            'version':type('Version',(),{'cuda':'synthetic'})})
        def __init__(self,ctx):
            super().__init__()
        def emissions(self,*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                if failure == 'cancel':
                    raise Cancelled()
                if failure == 'bad_output':
                    return np.zeros((3,4)),np.array([199.5,519.5,839.5]),{'windows':[]}
            return super().emissions(*args)
    monkeypatch.setattr(cli,'Runtime',FakeRuntime)
    monkeypatch.setattr(cli.importlib.metadata,'version',lambda _: 'synthetic')
    if failure == 'source_change':
        reads = iter([{'source':'initial'},{'source':'changed'}])
        monkeypatch.setattr(cli,'source_hashes',lambda:next(reads))
    output = root/'Dataset/output'
    result = cli.main(['dev','--output','Dataset/output'])
    assert result == (130 if failure == 'cancel' else 1)
    assert (output/'ES2011a.words.json').exists()
    assert not (output/'summary.json').exists()
    value = json.loads((output/'failure.json').read_text())
    assert value['no_summary_published'] is True
    assert value['status'] == ('cancelled' if failure == 'cancel' else 'failed')
    assert cli.main(['dev','--output','Dataset/output']) == 1


@pytest.mark.parametrize('bad',['revision','asr','empty_asr','meeting','duration','hash'])
def test_cli_preflight_before_gpu_and_cross_cwd(tmp_path,monkeypatch,bad):
    from meettrace_alignment import cli
    root = tmp_path/'repo'; folder = root/'Dataset';folder.mkdir(parents=True)
    rec,speech,recognition = inputs(folder)
    raw = rec.model_dump(mode='json');raw['normalized_path'] = 'Dataset/original.wav'
    hyp = recognition.model_dump()
    if bad == 'meeting':hyp['meeting_id'] = 'different'
    if bad == 'duration':hyp['duration_sec'] = 2.0
    if bad == 'hash':raw['normalized_sha256'] = '0'*64
    (folder/'recording.json').write_text(json.dumps(raw))
    (folder/'recognition.json').write_text(json.dumps(hyp))
    monkeypatch.setattr(cli,'REPOSITORY',root)
    monkeypatch.setattr(cli,'dataset_path',lambda p:root/p)
    monkeypatch.chdir(tmp_path)
    def forbidden(_):raise AssertionError('invalid input loaded GPU')
    monkeypatch.setattr(cli,'Runtime',forbidden)
    args = ['align','--output','Dataset/output','--recording','Dataset/recording.json',
        '--recognition','Dataset/recognition.json','--asr-version',
        '' if bad == 'empty_asr' else ('different' if bad == 'asr' else 'native-test'),
        '--revision','0' if bad == 'revision' else '1']
    assert cli.secure_recording_path(Path('Dataset/original.wav')) == rec.normalized_path
    assert cli.main(args) == 1
    assert json.loads((folder/'output/failure.json').read_text())['category'] != 'AssertionError'


def test_source_window_displacement_is_diagnostic_only(tmp_path):
    from meettrace_alignment.cli import source_window_review
    rec,speech,recognition = inputs(tmp_path)
    timeline = CtcAlignmentService(Stub(),'native-test')(rec,speech,recognition,1,context())
    review = source_window_review(timeline,[{'start_sample':16000,'end_sample':32000,'text':'A A'}])
    assert review['aligned_candidates_disjoint_from_native_source_window'] == 2
    assert review['maximum_disjoint_distance_seconds'] > .9
    assert timeline.words[0].start_sec < .01


def test_immutable_model_acquisition_resume_cancel_and_bad_cache(tmp_path,monkeypatch):
    import hashlib
    import io
    from meettrace_alignment import artifacts
    content = b'original fake model bytes'
    spec = {'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()}
    monkeypatch.setattr(artifacts,'LOCK',{'files':{'model.safetensors':spec},'model_id':'facebook/wav2vec2-base-960h','revision':'0'*40})
    class Response(io.BytesIO):
        headers = {'Content-Length':str(len(content))}
    calls = []
    def opener(url,timeout):
        calls.append(url)
        assert timeout == 30 and '/resolve/'+'0'*40+'/' in url
        return Response(content)
    stop = threading.Event()
    root = tmp_path/'cache'
    assert artifacts.acquire(stop,root=root,opener=opener) == root
    assert len(calls) == 1
    assert artifacts.acquire(stop,root=root,opener=opener) == root and len(calls) == 1
    (root/'model.safetensors').write_bytes(b'wrong')
    with pytest.raises(DataError,match='changed'):
        artifacts.acquire(stop,root=root,opener=opener)
    stop.set()
    with pytest.raises(InterruptedError):
        artifacts.acquire(stop,root=tmp_path/'cancel',opener=opener)
    assert not list((tmp_path/'cancel').glob('*.safetensors'))


def test_pipeline_publishes_adapter_words_and_failed_segment(tmp_path):
    import io
    import logging
    from meettrace_backend.persistence import Database,Repository,FileStore
    from meettrace_backend.audio.runner import AudioRunner
    from meettrace_backend.pipeline import Pipeline
    from meettrace_backend.pipeline.contracts import Services,Versions
    from meettrace_backend.pipeline.demo import synthetic_wav
    from meettrace_contracts import SpeakerTimeline,TranscriptResult,SummaryResult
    db = Database(tmp_path/'runtime.sqlite3');repo = Repository(db)
    files = FileStore(tmp_path/'meetings',repo)
    mid,_ = files.create_uploaded('Original PCM','original.wav',io.BytesIO(synthetic_wav()))
    audio = AudioRunner(repo,files,logging.getLogger('alignment-test'))
    class FullStub(Stub):
        def emissions(self,path,samples,ctx,progress=None):
            count = max(0,(samples-400)//320+1)
            sequence = [0]*count
            sequence[10],sequence[30],sequence[50] = 1,3,1
            return peaked(sequence),199.5+np.arange(count)*320,{'windows':[]}
    adapter = CtcAlignmentService(FullStub(),'native-test')
    versions = Versions(**{name:'test-v1' for name in Versions.model_fields}).model_copy(
        update={'asr':'native-test','alignment':adapter.version})
    def vad(r,ctx):
        return SpeechIntervals(meeting_id=r.meeting_id,duration_sec=r.duration_sec,model_version=versions.vad,
            intervals=[{'start_sec':0.1,'end_sec':1.9}])
    def asr(r,s,ctx):
        return Recognition(meeting_id=r.meeting_id,duration_sec=r.duration_sec,model_version=versions.asr,
            words=[RecognizedWord(word_id=f'original-{i}',text=t) for i,t in enumerate(['A','...','A'])])
    def speaker(r,s,ctx):
        return SpeakerTimeline(meeting_id=r.meeting_id,duration_sec=r.duration_sec,
            model_version=versions.speaker,speakers=[],intervals=[])
    def merge(r,w,s,revision,ctx):
        return TranscriptResult(meeting_id=r.meeting_id,duration_sec=r.duration_sec,model_version=versions.transcript,
            transcript_revision=revision,speakers=[],segments=[{'segment_id':'original-segment',
            'text':' '.join(word.text for word in w.words),'start_sec':None,'end_sec':None,
            'speaker_id':None,'alignment_status':'failed','needs_review':True}])
    def summary(t,revision,ctx):
        return SummaryResult(meeting_id=t.meeting_id,transcript_revision=t.transcript_revision,
            summary_revision=revision,model_version=versions.summary,key_points=[],decisions=[],action_items=[])
    try:
        assert audio.run_one()
        pipeline = Pipeline(repo,audio,Services(versions,vad,asr,adapter,speaker,merge,summary))
        assert pipeline.run(mid).status == 'completed'
        words = repo.get_result(mid,'words')
        assert words.alignment_version == adapter.version and words.model_version == 'native-test'
        assert words.transcript_revision == 1 and len(words.words) == 3
        assert [w.alignment_status for w in words.words] == ['aligned','failed','aligned']
        assert repo.get_result(mid,'transcript').segments[0].needs_review
        assert pipeline.run(mid).status == 'completed'
    finally:
        audio.close();db.close()
