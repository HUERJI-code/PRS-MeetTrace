"""Callable Step7 adapters and explicit sequential model assembly, without HTTP."""
from dataclasses import dataclass
import json
from pathlib import Path
import numpy as np
from meettrace_asr.runtime import inspect_audio, WhisperAsrService
from meettrace_alignment.runtime import CtcAlignmentService, preflight as alignment_preflight
from meettrace_alignment.ctc import targets,budget
from meettrace_alignment.config import POLICY as CTC_POLICY
from meettrace_backend.pipeline.contracts import Recording,Recognition
from meettrace_contracts import SpeechIntervals
from meettrace_data.io import DataError,secure_path
from .bundle import validate,metadata
from .defaults import default_bundle
from .acquisition import ensure_bundle
from .policy import POLICY,ASR_VERSION,code_stamp,verify_stamp,load_json
from .lifecycle import bounded_context,gpu_lease,scrub_failure


class ResourceLimit(DataError):
    """Explicit rejection before loading Robust, never truncation or fallback."""


def recording_from_audio(path,meeting_id):
    path=secure_path(path)
    if path.stat().st_size>POLICY['max_audio_bytes']:raise ResourceLimit('normalized audio byte limit exceeded')
    value=inspect_audio(path)
    return Recording(meeting_id=meeting_id,duration_sec=value['duration_sec'],normalized_path=path,
        normalized_sha256=value['audio_sha256'],normalized_samples=value['samples'])


def checked_recording(recording):
    recording=Recording.model_validate_json(recording.model_dump_json())
    path=secure_path(recording.normalized_path)
    if path.stat().st_size>POLICY['max_audio_bytes']:raise ResourceLimit('normalized audio byte limit exceeded')
    actual=inspect_audio(path)
    quantized=abs(actual['duration_sec']-recording.duration_sec)<=.5/16000+1e-12
    min_one=actual['samples']==1 and 0<recording.duration_sec<=1.5/16000
    if (actual['audio_sha256']!=recording.normalized_sha256 or actual['samples']!=recording.normalized_samples
            or not (quantized or min_one)):
        raise DataError('Recording and normalized PCM identity differ')
    return recording


def full_speech(recording):
    """Unused CLI placeholder, not a VAD prediction or a no-speech decision."""
    return SpeechIntervals(meeting_id=recording.meeting_id,duration_sec=recording.duration_sec,
                           model_version='inference-whole-audio-v1',intervals=[])


def checked_speech(recording,speech):
    if not isinstance(speech,SpeechIntervals):raise DataError('SpeechIntervals contract required')
    speech=SpeechIntervals.model_validate_json(speech.model_dump_json())
    if speech.meeting_id!=recording.meeting_id or speech.duration_sec!=recording.duration_sec:
        raise DataError('predicted speech and Recording identity differ')
    return speech


def checked_revision(revision):
    if type(revision) is not int or revision<1:raise DataError('positive integer transcript revision required')
    return revision


def recognition_budget(recognition):
    if not isinstance(recognition,Recognition) or len(recognition.words)>POLICY['max_words']:
        raise ResourceLimit('Recognition word budget exceeded')
    count=0
    for word in recognition.words:
        count+=len(word.text)
        if count>POLICY['max_text_characters']:raise ResourceLimit('Recognition text budget exceeded')
    if len(json.dumps(recognition.model_dump(),ensure_ascii=False).encode())>POLICY['max_json_bytes']:
        raise ResourceLimit('Recognition JSON budget exceeded')


class NoAcoustics:
    """Empty recognition or less than one receptive field needs no GPU forward."""
    def __init__(self,vocab):self.vocab=vocab
    def emissions(self,*args,**kwargs):
        return np.empty((0,len(self.vocab)),dtype=np.float32),np.empty(0),{'windows':[]}


@dataclass(frozen=True)
class Result:
    recognition: Recognition
    timeline: object
    asr_prediction: dict
    alignment_diagnostics: dict
    environments: dict
    emissions: object=None


class AsrAdapter:
    version=ASR_VERSION
    def __init__(self,assembly):self.assembly=assembly
    def __call__(self,recording,speech,context):
        return self.assembly.recognize(recording,speech,context)[0]


class AlignmentAdapter:
    def __init__(self,assembly):self.assembly=assembly;self.version=assembly.manifest['alignment_version']
    def __call__(self,recording,speech,recognition,transcript_revision,context):
        return self.assembly.align(recording,speech,recognition,transcript_revision,context)[0]


class Assembly:
    """No model remains resident between callable invocations.

    Supplied Context deadlines are preserved or shortened, never extended.
    The existing Pipeline's 120-second deadline is deliberately not changed.
    """
    def __init__(self,bundle=None,context=None,*,lease_dir=None,_factories=None):
        context=bounded_context(context)
        self.bundle=ensure_bundle(default_bundle() if bundle is None else secure_path(bundle),context)
        self.manifest=metadata(self.bundle,context)
        self.lease_dir=lease_dir;self._factories=_factories
        self.asr=AsrAdapter(self);self.alignment=AlignmentAdapter(self)

    def _stage(self,kind,call,context):
        runtime=None;failure=None;value=None;environment={};post_close={}
        try:
            context.check()
            if self._factories is None:
                from .runtime import WhisperRuntime,RobustRuntime
                factory=WhisperRuntime if kind=='asr' else RobustRuntime
            else:factory=self._factories[kind]
            runtime=factory(self.bundle,self.manifest,context)
            value=call(runtime)
            environment=runtime.environment()
            if environment.get('cuda_peak_allocated_bytes',0)>POLICY['max_gpu_allocated_bytes']:
                raise ResourceLimit('observed GPU allocated memory exceeded safety budget')
            context.check()
        except BaseException as exc:
            failure=scrub_failure(exc,kind)
        finally:
            if runtime is not None:
                try:post_close=runtime.close()
                except BaseException as exc:
                    close_failure=scrub_failure(exc,kind+' release')
                    if failure is None:failure=close_failure
        # Raise outside except: the original exception is not retained as __context__.
        if failure is not None:
            if runtime is not None:failure.resource_after_close=post_close
            raise failure from None
        return value,{**environment,**post_close}

    def _recognize(self,recording,speech,context,progress=None):
        def call(runtime):
            runtime.progress=progress
            service=WhisperAsrService(runtime);service.version=ASR_VERSION
            result=service(recording,speech,context)
            recognition_budget(result)
            prediction=runtime.last_prediction
            if len(json.dumps(prediction,ensure_ascii=False).encode())>POLICY['max_json_bytes']:
                raise ResourceLimit('raw ASR evidence JSON budget exceeded')
            return result,prediction
        return self._stage('asr',call,context)

    def _align(self,recording,speech,recognition,revision,context,progress=None):
        recognition_budget(recognition)
        _,_,_,audio=alignment_preflight(recording,speech,recognition,revision,ASR_VERSION,context)
        vocab=load_json(self.bundle/'alignment/vocab.json')
        frames=max(0,(audio['samples']-400)//320+1)
        try:
            labels,_,_=targets(recognition.words,vocab)
            budget(frames,2*len(labels)+1,CTC_POLICY['checkpoint_frames'])
        except DataError:
            raise ResourceLimit('CTC frame/state/cell/memory budget exceeded before Robust loading') from None
        def align(runtime):
            service=CtcAlignmentService(runtime,ASR_VERSION);service.version=self.alignment.version
            timeline,diagnostic=service.align(recording,speech,recognition,revision,context,progress=progress)
            if [(w.word_id,w.text) for w in timeline.words]!=[(w.word_id,w.text) for w in recognition.words]:
                raise DataError('alignment changed recognition word identity')
            if len(json.dumps(diagnostic,ensure_ascii=False).encode())>POLICY['max_json_bytes']:
                raise ResourceLimit('alignment diagnostics JSON budget exceeded')
            return timeline,diagnostic,getattr(runtime,'last_emissions',None)
        if not recognition.words or frames==0:
            result=align(NoAcoustics(vocab));context.check()
            return result,{'gpu_model_loaded':False,'reason':'empty recognition or audio shorter than RF400'}
        return self._stage('alignment',align,context)

    def _start(self,recording,context):
        context=bounded_context(context);stamp=code_stamp()
        return checked_recording(recording),context,stamp

    def recognize(self,recording,speech,context):
        recording,context,stamp=self._start(recording,context)
        speech=checked_speech(recording,speech)
        with gpu_lease(context,self.lease_dir):
            validate(self.bundle,context);verify_stamp(stamp)
            (recognition,prediction),environment=self._recognize(recording,speech,context)
            context.check();validate(self.bundle,context);verify_stamp(stamp)
            return recognition,prediction,environment

    def align(self,recording,speech,recognition,revision,context):
        recording,context,stamp=self._start(recording,context)
        speech=checked_speech(recording,speech);checked_revision(revision)
        with gpu_lease(context,self.lease_dir):
            validate(self.bundle,context);verify_stamp(stamp)
            (timeline,diagnostic,emissions),environment=self._align(recording,speech,recognition,revision,context)
            context.check();validate(self.bundle,context);verify_stamp(stamp)
            return timeline,diagnostic,environment

    def infer(self,recording,context,*,speech=None,revision=1,progress=None):
        recording,context,stamp=self._start(recording,context)
        speech=checked_speech(recording,full_speech(recording) if speech is None else speech)
        checked_revision(revision)
        with gpu_lease(context,self.lease_dir):
            validate(self.bundle,context);verify_stamp(stamp)
            (recognition,prediction),asr_env=self._recognize(recording,speech,context,progress)
            context.check();validate(self.bundle,context);verify_stamp(stamp)
            (timeline,diagnostic,emissions),align_env=self._align(recording,speech,recognition,revision,context,progress)
            context.check();validate(self.bundle,context);verify_stamp(stamp)
            return Result(recognition,timeline,prediction,diagnostic,{'asr':asr_env,'alignment':align_env},emissions)
