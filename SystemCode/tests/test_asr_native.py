"""Native timestamp policy stubs: no model/GPU/AMI/network in CI."""
from contextlib import nullcontext
from types import SimpleNamespace
import json
import threading
import time
import numpy as np
import pytest
from meettrace_asr.config import Config
from meettrace_asr.native import NativeRuntime, NativeWhisperAsrService, identity
from meettrace_asr.runtime import Runtime, WhisperAsrService
from meettrace_backend.pipeline.contracts import Context, Cancelled, Recording
from meettrace_contracts import SpeechIntervals


class Tensor:
    def __init__(self, values): self.values = values
    def to(self, *args, **kwargs): return self
    def tolist(self): return self.values


def runtime(terminal=2):
    value = NativeRuntime.__new__(NativeRuntime)
    value.config, value.dtype = Config(), 'float16'
    value.torch = SimpleNamespace(inference_mode=nullcontext)
    value.StoppingCriteria = object
    value.StoppingCriteriaList = list
    value.synchronize = lambda: None
    value.processor = type('Processor', (), {
        '__call__': lambda self, waveform, **kwargs: SimpleNamespace(input_features=Tensor([]), attention_mask=Tensor([])),
        'batch_decode': lambda self, ids, **kwargs: [' hello world '],
        'tokenizer': SimpleNamespace(decode=lambda ids, **kwargs: 'hello')})()
    raw = {'sequences': Tensor([7, 8, terminal])}
    output = {'sequences': Tensor([[1, 2]]), 'segments': [[
        {'result': raw, 'start': 0., 'end': 10., 'tokens': Tensor([1])},
        {'result': raw, 'start': 10., 'end': 30.5, 'tokens': Tensor([2])}]]}
    value.generate_kwargs = []
    def generate(*args, **kwargs):
        value.generate_kwargs.append(kwargs)
        kwargs['stopping_criteria'][0](None, None)
        return output
    value.model = SimpleNamespace(generate=generate, generation_config=SimpleNamespace(eos_token_id=2))
    return value


def context(): return Context(threading.Event(), time.monotonic()+30)


@pytest.mark.parametrize('terminal,ended', [(2,True), (8,False)])
def test_native_protocol_raw_generation_and_bounds(terminal, ended):
    value = runtime(terminal)
    assert value.decode(np.zeros(480000), context()) == 'hello world'
    assert len(value.last_decode['raw_generation_calls']) == 1  # shared raw call across two segments
    assert value.last_decode['ended_with_eos'] is ended
    assert value.last_decode['possible_token_cap'] is not ended
    assert value.last_decode['segments'][1]['outside_input']
    kwargs = value.generate_kwargs[0]
    assert kwargs['return_timestamps'] and kwargs['return_segments']
    assert kwargs['condition_on_prev_tokens'] is False and kwargs['max_new_tokens'] == 440
    for samples in (0,480001):
        with pytest.raises(ValueError): value.decode(np.zeros(samples), context())


def test_identity_adapter_and_legacy_identity_unchanged(monkeypatch):
    config = Config()
    assert config.identity() == 'b9a6f26cf02e6673818feea99f76e17ad44722a4fcc9d2914ee57531bcde26e7'
    assert identity(config) != config.identity()
    value = runtime()
    old = WhisperAsrService(value)
    new = NativeWhisperAsrService(value)
    assert old.version != new.version
    with pytest.raises(TypeError): NativeWhisperAsrService(SimpleNamespace(config=config))
    monkeypatch.setattr(Runtime, 'infer', lambda *a, **kw: {'config_sha256': config.identity()})
    assert value.infer(None, context())['config_sha256'] == identity(config)


def test_native_token_iteration_cancel_has_no_late_result():
    value = runtime()
    active = context()
    def generate(*args, **kwargs):
        active.stop.set()
        kwargs['stopping_criteria'][0](None, None)
        pytest.fail('late generation returned')
    value.model.generate = generate
    with pytest.raises(Cancelled): value.decode(np.zeros(16000), active)
    assert not hasattr(value, 'last_decode')


def test_full_dev_cli_predictions_before_references(tmp_path, monkeypatch):
    from meettrace_asr import native_cli
    written, read = [], []
    mids = ['ES2011a','ES2011b','ES2011c','ES2011d']
    class Data:
        manifest_sha256 = 'manifest'
        def __init__(self, root): pass
        def inference_inputs(self, split):
            assert split == 'dev'
            return [{'meeting_id': mid, 'audio_path': tmp_path / (mid+'.wav'),
                     'audio_sha256': 'audio', 'duration_sec': 1.} for mid in mids]
        def reference(self, mid):
            assert all(m+'.prediction.json' in written for m in mids)
            read.append(mid)
            return {'speakers': []}
    class Stub:
        torch = SimpleNamespace(cuda=SimpleNamespace(get_device_name=lambda _: 'stub'), version=SimpleNamespace(cuda='stub'))
        def __init__(self, config, active): pass
        def decode(self, waveform, active): return ''
        def infer(self, path, active, progress):
            return {'audio_sha256':'audio','duration_sec':1.,'samples':16000,'text':'',
                    'chunks':[{'generation':{'possible_token_cap':False,'segments':[]}}], 'inference_seconds':0.}
    def write(path, value):
        written.append(path.name)
        path.write_text(json.dumps(value), encoding='utf8')
    monkeypatch.setattr(native_cli, 'SharedDataset', Data)
    monkeypatch.setattr(native_cli, 'NativeRuntime', Stub)
    monkeypatch.setattr(native_cli, 'write_json', write)
    monkeypatch.setattr(native_cli, 'dataset_path', lambda value: tmp_path / value)
    monkeypatch.setattr(native_cli.importlib.metadata, 'version', lambda _: 'stub')
    assert native_cli.main(['--output','out']) == 0
    assert read == mids and written[-1] == 'summary.json'


def test_native_adapter_recognition_has_distinct_version_no_word_times(tmp_path):
    value = runtime()
    value.infer = lambda path, active: {'text': 'Hello world.', 'audio_sha256': 'a'*64,
                                      'samples': 16000, 'duration_sec': 1.}
    native = NativeWhisperAsrService(value)
    recording = Recording(meeting_id='m', duration_sec=1., normalized_path=tmp_path/'x.wav',
                          normalized_sha256='a'*64, normalized_samples=16000)
    speech = SpeechIntervals(meeting_id='m', duration_sec=1., model_version='predicted-vad', intervals=[])
    result = native(recording, speech, context())
    assert result.model_version == native.version != WhisperAsrService(value).version
    assert result.duration_sec == recording.duration_sec
    assert [w.text for w in result.words] == ['Hello', 'world.']
    assert set(result.words[0].model_dump()) == {'word_id','text'}


@pytest.mark.parametrize('error,exit_code', [(Cancelled,130),(ValueError,1)])
def test_native_cli_partial_failure_no_reference_or_summary(tmp_path, monkeypatch, capsys, error, exit_code):
    from meettrace_asr import native_cli
    reads, calls = [], []
    class Data:
        def __init__(self, root): pass
        def inference_inputs(self, split):
            return [{'meeting_id':m, 'audio_path':tmp_path/m, 'audio_sha256':'audio', 'duration_sec':1.}
                    for m in ['ES2011a','ES2011b']]
        def reference(self, mid): pytest.fail('reference read after prediction failure')
    class Stub:
        def __init__(self, config, active): pass
        def decode(self, waveform, active): return ''
        def infer(self, path, active, progress):
            calls.append(path.name)
            if len(calls) == 2: raise error('private details')
            return {'audio_sha256':'audio','duration_sec':1.,'samples':16000,'text':'', 'chunks':[]}
    def write(path, value): path.write_text(json.dumps(value), encoding='utf8')
    monkeypatch.setattr(native_cli, 'SharedDataset', Data)
    monkeypatch.setattr(native_cli, 'NativeRuntime', Stub)
    monkeypatch.setattr(native_cli, 'dataset_path', lambda value: tmp_path / value)
    monkeypatch.setattr(native_cli, 'write_json', write)
    monkeypatch.setattr(native_cli, 'failure_record', lambda out, value: write(out/'failure.json', value))
    assert native_cli.main(['--output','out']) == exit_code
    assert (tmp_path/'out/ES2011a.prediction.json').exists()
    assert not (tmp_path/'out/summary.json').exists()
    failure = json.loads((tmp_path/'out/failure.json').read_text())
    assert failure['no_summary_published'] and failure['status'] == ('cancelled' if exit_code == 130 else 'failed')
    assert 'private' not in capsys.readouterr().err
    before = (tmp_path/'out/failure.json').read_bytes()
    assert native_cli.main(['--output','out']) == 1
    assert (tmp_path/'out/failure.json').read_bytes() == before and len(calls) == 2
