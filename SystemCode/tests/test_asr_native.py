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
from meettrace_backend.pipeline.contracts import Context, Cancelled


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
