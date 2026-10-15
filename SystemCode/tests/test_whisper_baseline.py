"""Offline synthetic/stub coverage: CI has no torch, weights, AMI or network."""
import hashlib
import io
import json
import threading
import time
import wave
from contextlib import nullcontext
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from meettrace_asr.config import Config, dataset_path
from meettrace_asr import artifacts
from meettrace_asr.scoring import normalize, score, aggregate, reference_text
from meettrace_asr.runtime import windows, inspect_audio, WhisperAsrService
from meettrace_backend.pipeline.contracts import Context, Cancelled, Recording
from meettrace_contracts import SpeechIntervals
from meettrace_data.io import DataError, digest


def context():
    return Context(threading.Event(), time.monotonic() + 30)


@pytest.mark.parametrize('value', [{'revision':'main'}, {'model_id':'openai/whisper-tiny'},
    {'prompt':'hello'}, {'num_beams':True}, {'chunk_seconds':30.0}, {'do_sample':0},
    {'max_new_tokens':441}, {'seed':True}, {'language':'auto'}])
def test_config_is_frozen_and_strict(value):
    with pytest.raises(ValidationError):
        Config.model_validate(value)


def test_config_identity_and_paths():
    assert Config().identity() == Config.model_validate_json(Config().model_dump_json()).identity()
    with pytest.raises(DataError):
        Config(device='cpu').checked()
    assert Config(device='cpu', dtype='float32').checked()
    for path in ('../Dataset/escape', 'SystemCode/x', '/tmp/model'):
        with pytest.raises(DataError):
            dataset_path(path)


def test_runtime_rejects_bypassed_config_before_loading_model():
    from meettrace_asr.runtime import Runtime
    with pytest.raises(ValidationError):
        Runtime(Config().model_copy(update={'num_beams': 2}), context())


def test_decode_uses_eos_retaining_model_output_for_cap_diagnostics():
    from meettrace_asr.runtime import Runtime
    class Tensor:
        shape = (1, 9)
        def __init__(self, terminal): self.terminal = terminal
        def __getitem__(self, key): return SimpleNamespace(item=lambda:self.terminal)
        def to(self,*args,**kwargs): return self
    class Processor:
        def __call__(self,*args,**kwargs):
            return SimpleNamespace(input_features=Tensor(0),attention_mask=Tensor(0))
        def batch_decode(self,ids,**kwargs):
            assert isinstance(ids,Tensor)
            return ['same decoded text']
    runtime = object.__new__(Runtime)
    runtime.config = Config()
    runtime.dtype = 'stub-float16'
    runtime.processor = Processor()
    runtime.torch = SimpleNamespace(inference_mode=nullcontext)
    runtime.StoppingCriteria = object
    runtime.StoppingCriteriaList = list
    runtime.synchronize = lambda:None
    captured = {}
    def generate(*args,**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(sequences=Tensor(50257))
    runtime.model = SimpleNamespace(generate=generate,generation_config=SimpleNamespace(eos_token_id=50257))
    assert runtime.decode([],context()) == 'same decoded text'
    assert captured['return_dict_in_generate'] is True
    assert captured['return_timestamps'] is False
    assert runtime.last_decode == dict(token_sequence_length=9,ended_with_eos=True,possible_token_cap=False)
    runtime.model.generate = lambda *a,**k: SimpleNamespace(sequences=Tensor(99))
    runtime.decode([],context())
    assert runtime.last_decode['possible_token_cap'] is True


def test_normalization_frozen_examples():
    assert normalize("Café, DON'T.  Twenty-one 21? it’s [noise]") == ['cafe','dont','twenty','one','21','its','noise']
    assert normalize(' \t—…') == []
    assert normalize('a b a') == ['a','b','a']


def test_edit_counts_and_corpus_weighting():
    s = score('a b c d', 'a x c e f')
    assert s == dict(substitutions=2,deletions=0,insertions=1,reference_words=4,hypothesis_words=5,errors=3,wer=.75)
    assert score('a b', 'a')['deletions'] == 1
    assert score('', 'a')['wer'] is None
    assert score('', 'a')['insertions'] == 1
    assert score('', '')['errors'] == 0
    assert aggregate([score('a b c d','a b c d'), score('a','x')])['wer'] == .2
    assert aggregate([score('', 'a')])['wer'] is None


def test_reference_is_time_ordered_with_stable_ties():
    def word(text, start):
        return {'text':text,'lexical':True,'time':{'start_sec':start}}
    ref = {'speakers':[{'agent':'B','words':[word('later',2),word('b',1)]},
                       {'agent':'A','words':[word('a',1),word('a2',1),{'lexical':False}]}]}
    assert reference_text(ref) == 'a a2 b later'


def wav(path, samples=480001):
    with wave.open(str(path),'wb') as audio:
        audio.setparams((1,2,16000,0,'NONE','not compressed'))
        audio.writeframes(b'\0\0' * samples)
    return path


def test_fixed_audio_windows_no_overlap_gap_or_text_removal(tmp_path):
    path = wav(tmp_path/'input.wav')
    assert windows(480001) == [(0,480000),(480000,480001)]
    assert windows(960000) == [(0,480000),(480000,960000)]
    assert inspect_audio(path)['samples'] == 480001
    with pytest.raises(DataError):
        windows(0)
    # Exercise real inference loop with deterministic original synthetic PCM,
    # replacing only model decode. Repeat boundary text is deliberately retained.
    from meettrace_asr.runtime import Runtime
    runtime = object.__new__(Runtime)
    runtime.config = Config()
    runtime.synchronize = lambda: None
    lengths = []
    def decode(audio, ctx):
        lengths.append(len(audio))
        return 'repeat'
    runtime.decode = decode
    result = runtime.infer(path, context())
    assert result['text'] == 'repeat repeat'
    assert lengths == [480000,1]
    assert [(c['start_sample'],c['end_sample']) for c in result['chunks']] == windows(480001)
    assert not any('word' in k or 'timestamp' in k for k in result)


def test_cancelled_inference_does_not_return_partial_result(tmp_path):
    from meettrace_asr.runtime import Runtime
    runtime = object.__new__(Runtime)
    runtime.config = Config()
    runtime.synchronize = lambda: None
    ctx = context()
    def decode(audio, ctx):
        ctx.stop.set()
        return 'must not publish'
    runtime.decode = decode
    with pytest.raises(Cancelled):
        runtime.infer(wav(tmp_path/'input.wav'), ctx)


def test_adapter_no_times_reference_hints_and_late_cancel(tmp_path):
    path = wav(tmp_path/'input.wav',16000)
    recording = Recording(meeting_id='m', duration_sec=1.0, normalized_path=path,
        normalized_sha256=digest(path),normalized_samples=16000)
    speech = SpeechIntervals(meeting_id='m',duration_sec=1.0,model_version='predicted-vad',intervals=[])
    calls = []
    def infer(p, ctx):
        calls.append(p)
        return {**inspect_audio(p),'text':'Hello world.'}
    runtime = SimpleNamespace(config=Config(),infer=infer)
    adapter = WhisperAsrService(runtime)
    result = adapter(recording,speech,context())
    assert calls == [path]
    assert result.model_version == adapter.version
    assert [w.text for w in result.words] == ['Hello','world.']
    assert set(result.words[0].model_dump()) == {'word_id','text'}
    rounded = recording.model_copy(update={'duration_sec': 16000.4/16000})
    rounded_speech = speech.model_copy(update={'duration_sec': rounded.duration_sec})
    assert adapter(rounded,rounded_speech,context()).duration_sec == rounded.duration_sec
    wrong = recording.model_copy(update={'duration_sec': 16001/16000})
    with pytest.raises(DataError):
        adapter(wrong,speech.model_copy(update={'duration_sec':wrong.duration_sec}),context())
    def cancelled(p,ctx):
        value = infer(p,ctx)
        ctx.stop.set()
        return value
    runtime.infer = cancelled
    with pytest.raises(Cancelled):
        adapter(recording,speech,context())


def test_adapter_one_normalized_sample_quantization(tmp_path):
    path = wav(tmp_path/'tiny.wav',1)
    recording = Recording(meeting_id='m',duration_sec=1/96000,normalized_path=path,
        normalized_sha256=digest(path),normalized_samples=1)
    runtime = SimpleNamespace(config=Config(),infer=lambda p,c:{**inspect_audio(p),'text':''})
    adapter = WhisperAsrService(runtime)
    speech = SpeechIntervals(meeting_id='m',duration_sec=recording.duration_sec,model_version='vad',intervals=[])
    assert adapter(recording,speech,context()).duration_sec == 1/96000
    bad = recording.model_copy(update={'duration_sec':2/16000})
    with pytest.raises(DataError):
        adapter(bad,speech.model_copy(update={'duration_sec':bad.duration_sec}),context())


def test_artifact_acquisition_reuse_restart_and_validation(tmp_path,monkeypatch):
    data = b'safe synthetic model bytes'
    spec = {'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    monkeypatch.setattr(artifacts,'LOCK',{'model_id':'openai/whisper-small','revision':'a'*40,'files':{'model.safetensors':spec}})
    calls = []
    class Response(io.BytesIO):
        headers = {'Content-Length':str(len(data))}
    def opener(url,timeout):
        calls.append(url)
        assert timeout == 30
        return Response(data)
    root = tmp_path/'model'
    artifacts.acquire(threading.Event(),root=root,opener=opener)
    artifacts.acquire(threading.Event(),root=root,opener=lambda *a,**k:pytest.fail('network reuse'))
    assert len(calls)==1
    (root/'.asr-download-dead-owner').write_bytes(b'partial')
    artifacts.validate(root)
    (root/'model.safetensors').write_bytes(b'changed')
    with pytest.raises(DataError):
        artifacts.acquire(threading.Event(),root=root,opener=opener)
    (root/'model.safetensors').unlink()
    class Broken(Response):
        def read(self,n):
            raise TimeoutError('synthetic timeout')
    with pytest.raises(TimeoutError):
        artifacts.acquire(threading.Event(),root=root,opener=lambda *a,**k:Broken(data))
    assert sorted(p.name for p in root.iterdir()) == ['.asr-download-dead-owner']
    artifacts.acquire(threading.Event(),root=root,opener=opener)
    (root/'pytorch_model.bin').write_bytes(b'pickle')
    with pytest.raises(DataError):
        artifacts.validate(root)


def test_download_rejects_short_changed_cancelled_and_hosts(tmp_path,monkeypatch):
    monkeypatch.setattr(artifacts,'LOCK',{'model_id':'openai/whisper-small','revision':'a'*40,
        'files':{'model.safetensors':{'bytes':4,'sha256':hashlib.sha256(b'abcd').hexdigest()}}})
    class Response(io.BytesIO):
        headers = {}
    for content in (b'abc',b'abce',b'abcde'):
        with pytest.raises(DataError):
            artifacts.acquire(threading.Event(),root=tmp_path,opener=lambda *a,**k:Response(content))
        assert not list(tmp_path.iterdir())
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        artifacts.acquire(stop,root=tmp_path)
    for url in ('http://huggingface.co/x','https://evil.com/x','https://huggingface.co.evil.com/x','https://user@huggingface.co/x'):
        with pytest.raises(DataError):
            artifacts.check_url(url)


def test_cli_validation_offline_and_no_mutation_existing_output(tmp_path,monkeypatch,capsys):
    from meettrace_asr import cli
    monkeypatch.setattr(cli,'validate',lambda: (_ for _ in ()).throw(DataError('missing')))
    assert cli.main(['validate']) == 1
    monkeypatch.setattr(cli,'dataset_path',lambda _:tmp_path)
    assert cli.main(['infer','--audio','Dataset/missing.wav']) == 1
    assert not list(tmp_path.iterdir())


def test_cli_refuses_changed_audio_summary_and_restores_signals(tmp_path,monkeypatch):
    import signal
    from meettrace_asr import cli, runtime
    from meettrace_data import index
    output = tmp_path/'newrun'
    handlers = {s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    monkeypatch.setattr(cli,'dataset_path',lambda _:output)
    class FakeRuntime:
        def __init__(self,*args): pass
        def decode(self,*args): return ''
        def infer(self,*args,**kwargs):
            return {'audio_sha256':'b'*64,'duration_sec':1.0,'samples':16000}
    class Dataset:
        def __init__(self,*args): pass
        def inference_inputs(self,split):
            assert split == 'dev'
            return [{'meeting_id':'m','audio_path':'audio','audio_sha256':'a'*64,'duration_sec':1.0}]
        def reference(self,*args): pytest.fail('references read before completed predictions')
    monkeypatch.setattr(runtime,'Runtime',FakeRuntime)
    monkeypatch.setattr(index,'SharedDataset',Dataset)
    assert cli.main(['baseline']) == 1
    assert not (output/'summary.json').exists()
    assert json.loads((output/'failure.json').read_text())['category'] == 'ValueError'
    assert all(signal.getsignal(s) is h for s,h in handlers.items())
    monkeypatch.setattr(cli,'write_json',lambda *args: (_ for _ in ()).throw(OSError('disk full')))
    cli.failure_record(output,{'status':'failed'})
