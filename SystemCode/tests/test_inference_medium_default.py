"""Default adoption and v5 safety regressions, without models or research imports."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np
import pytest
from meettrace_data.io import DataError
from meettrace_inference import defaults, cli, service, runtime, policy, acquisition
from meettrace_inference.config import Config
from meettrace_inference.decode_control import character_periodic, whole_candidate_safety, schedule
from test_inference_candidate import context, pcm


def test_medium_default_is_relative_and_missing_release_fails_closed(tmp_path,monkeypatch):
    monkeypatch.setattr(defaults,'REPOSITORY',tmp_path)
    monkeypatch.setattr(acquisition,'RELEASE',tmp_path/'unconfigured-release.json')
    expected=tmp_path/'Dataset/bundles/medium-hf-v1'
    assert defaults.default_bundle()==expected
    with pytest.raises((DataError,FileNotFoundError)):
        service.Assembly(context=context())
    assert Config().model_id=='openai/whisper-medium'
    assert policy.ASR_VERSION.startswith('whisper-medium-ft-v5-')


def test_v5_character_and_empty_candidate_safety():
    assert character_periodic('a'*39) is None
    assert character_periodic('a'*40)['period']==1
    assert not whole_candidate_safety('spoken words','...')['acceptable']
    assert whole_candidate_safety('','')['completed_empty']


def test_v5_untriggered_primary_is_verbatim():
    primary={'text':'  literal  text ','generation':{'segments':[]}}
    trace={'calls':[],'completed':False}
    result=schedule(b'\0\0',0,primary,trace,lambda *_:pytest.fail('unexpected fallback'),lambda _: '',context())
    assert result['text']==primary['text'] and result['selected']=='primary'


def test_runtime_uses_selected_v5_text_and_medium_identity(tmp_path,monkeypatch):
    rec=pcm(tmp_path/'audio.wav',480001)
    engine=runtime.WhisperRuntime.__new__(runtime.WhisperRuntime)
    engine.config=Config();engine.weight_identity={'base_model_revision':engine.config.revision,'weights_sha256':'fixture'}
    engine.torch=NS(cuda=NS(max_memory_allocated=lambda _:0))
    engine.synchronize=lambda:None
    seen=[]
    def window(rt,data,start,ctx):
        seen.append((start,len(data)))
        return {'primary':{'text':'primary'},'control':{'text':' chosen ' if start==0 else 'last'},'primary_trace':{},'timings':{}}
    monkeypatch.setattr(runtime,'window',window)
    result=engine.infer(rec.normalized_path,context())
    assert seen==[(0,960000),(480000,2)]
    assert result['text']==' chosen  last'
    assert result['model_id']=='openai/whisper-medium'
    assert result['base_model_revision']==Config().revision
    assert result['model_version']==policy.ASR_VERSION
    assert result['chunks'][0]['primary']['text']=='primary'


def test_documented_and_synthetic_versions_match_runtime_identity():
    root=Path(policy.ROOT).parent
    assert policy.ASR_VERSION in (root/'README.md').read_text(encoding='utf8')
    for name in ('recognition.synthetic.json','words.synthetic.json'):
        value=json.loads((root/'examples'/name).read_text(encoding='utf8'))
        assert value['model_version']==policy.ASR_VERSION
