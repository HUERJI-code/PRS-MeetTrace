"""Boundary and integration regressions for explicit VAD conditioning."""
import numpy as np
import pytest
from meettrace_vad.postprocessing import Postprocessing, postprocess, PostprocessedVadService
from meettrace_contracts import SpeechIntervals
from meettrace_backend.pipeline.contracts import Recording, Context, Cancelled
import threading,time
from pathlib import Path


def test_raw_identity_no_mutation_and_version():
    mask=np.array([True,False,True])
    result=postprocess(mask,641,Postprocessing())
    np.testing.assert_array_equal(result,mask)
    assert result is not mask
    assert Postprocessing().version('base')=='base'
    assert Postprocessing(21,0,.5).version('base') == Postprocessing(21,0.0,.5).version('base')
    assert Postprocessing(5).version('base')!=Postprocessing(11).version('base')


def test_median_edges_and_digital_silence():
    np.testing.assert_array_equal(postprocess(np.array([True,False,False]),960,Postprocessing(3)),[True,False,False])
    np.testing.assert_array_equal(postprocess(np.array([False,True,False]),960,Postprocessing(3)),[False,False,False])
    assert not postprocess(np.zeros(6000,dtype=bool),6000*320,Postprocessing(21,.2,.5)).any()


def test_gap_inclusive_internal_only_and_actual_tail():
    m=np.array([False,True,False,False,True,False])
    np.testing.assert_array_equal(postprocess(m,1920,Postprocessing(1,.04)),[False,True,True,True,True,False])
    np.testing.assert_array_equal(postprocess(m,1920,Postprocessing(1,.02)),m)
    # Keep exactly 0.5s; remove a final partial frame whose real duration is <0.02s.
    m=np.r_[np.ones(25,dtype=bool),False,True]
    out=postprocess(m,26*320+1,Postprocessing(1,0,.02))
    assert out[:25].all() and not out[-1]
    assert postprocess(np.ones(25,dtype=bool),8000,Postprocessing(1,0,.5)).all()


@pytest.mark.parametrize('kwargs',[{'median_frames':2},{'median_frames':True},{'max_gap_sec':float('nan')},{'min_speech_sec':-1}])
def test_invalid_config(kwargs):
    with pytest.raises(ValueError): Postprocessing(**kwargs)


def test_service_metadata_timeline_and_cancellation(tmp_path):
    rec=Recording(meeting_id='m',duration_sec=.1,normalized_samples=1600,normalized_path=tmp_path/'a.wav',normalized_sha256='0'*64)
    class Base:
        version='base'
        def __call__(self,r,c):
            return SpeechIntervals(meeting_id='m',duration_sec=.1,model_version=self.version,
                                   intervals=[{'start_sec':.04,'end_sec':.06}])
    ctx=Context(threading.Event(),time.monotonic()+120)
    service=PostprocessedVadService(Base(),Postprocessing(3))
    result=service(rec,ctx)
    assert result.intervals==[] and result.meeting_id=='m' and result.model_version==service.version
    ctx.stop.set()
    with pytest.raises(Cancelled): service(rec,ctx)
