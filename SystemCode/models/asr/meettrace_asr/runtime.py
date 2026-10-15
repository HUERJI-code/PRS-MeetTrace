"""Audio-only local inference. Input windows have times; recognized words do not."""
import importlib.metadata
import os
import time
import wave
import numpy as np
from meettrace_data.io import DataError, digest, secure_path
from .artifacts import validate
from .config import Config, LOCK


def windows(samples, chunk_samples=480000):
    if type(samples) is not int or samples <= 0 or type(chunk_samples) is not int or chunk_samples <= 0:
        raise DataError('invalid audio sample/window count')
    return [(start, min(samples, start + chunk_samples)) for start in range(0, samples, chunk_samples)]


def inspect_audio(path):
    path = secure_path(path)
    with wave.open(str(path), 'rb') as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth(), audio.getcomptype()) != (1, 16000, 2, 'NONE'):
            raise DataError('ASR requires normalized 16k mono PCM16 WAV')
        samples = audio.getnframes()
        if not 0 < samples <= 3600 * 16000:
            raise DataError('ASR recording duration out of bounds')
        if len(audio.readframes(samples)) != samples * 2:
            raise DataError('truncated normalized WAV')
    return {'audio_sha256': digest(path), 'samples': samples, 'duration_sec': samples / 16000}


class Runtime:
    def __init__(self, config: Config, context):
        config = Config.model_validate_json(config.model_dump_json()).checked()
        self.config = config
        context.check()
        root = validate()
        if os.environ.get('CUBLAS_WORKSPACE_CONFIG') not in (None, ':4096:8'):
            raise DataError('CUBLAS_WORKSPACE_CONFIG differs from frozen baseline')
        os.environ['CUBLAS_WORKSPACE_CONFIG'] = ':4096:8'
        # Optional imports: offline unit/HTTP CI never imports torch/transformers.
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor, StoppingCriteria, StoppingCriteriaList
        self.torch = torch
        self.StoppingCriteria = StoppingCriteria
        self.StoppingCriteriaList = StoppingCriteriaList
        expected = {'torch': '2.10.0', 'transformers': '4.57.6', 'safetensors': '0.7.0'}
        for package, version in expected.items():
            if importlib.metadata.version(package).split('+')[0] != version:
                raise DataError('ASR runtime version differs: ' + package)
        if config.device.startswith('cuda') and not torch.cuda.is_available():
            raise DataError('explicit CUDA device unavailable; no CPU fallback')
        torch.manual_seed(0)
        torch.use_deterministic_algorithms(True)
        if config.device.startswith('cuda'):
            torch.backends.cuda.matmul.allow_tf32 = False
            torch.backends.cudnn.allow_tf32 = False
        self.dtype = getattr(torch, config.dtype)
        self.processor = WhisperProcessor.from_pretrained(root, local_files_only=True)
        self.model = WhisperForConditionalGeneration.from_pretrained(
            root, local_files_only=True, use_safetensors=True, torch_dtype=self.dtype,
            attn_implementation='eager').to(config.device).eval()
        self.model.generation_config.forced_decoder_ids = None
        context.check()

    def synchronize(self):
        if self.config.device.startswith('cuda'):
            self.torch.cuda.synchronize(self.config.device)

    def decode(self, waveform, context):
        context.check()
        features = self.processor(waveform, sampling_rate=16000, return_tensors='pt',
                                  return_attention_mask=True)
        inputs = features.input_features.to(self.config.device, dtype=self.dtype)
        mask = features.attention_mask.to(self.config.device)
        base = self.StoppingCriteria

        class Check(base):
            def __call__(self, input_ids, scores, **kwargs):
                context.check()
                return False

        with self.torch.inference_mode():
            ids = self.model.generate(inputs, attention_mask=mask, language='english', task='transcribe',
                do_sample=False, num_beams=1, max_new_tokens=440, return_timestamps=False,
                condition_on_prev_tokens=False, temperature=0.0,
                return_dict_in_generate=True,
                stopping_criteria=self.StoppingCriteriaList([Check()]))
        # Whisper's default tensor output strips EOS. The documented raw
        # ModelOutput retains prefix/EOS, required for honest cap diagnostics.
        ids = ids.sequences
        self.synchronize()
        context.check()
        terminal = int(ids[0, -1].item())
        self.last_decode = {'token_sequence_length': int(ids.shape[-1]),
                            'ended_with_eos': terminal == self.model.generation_config.eos_token_id,
                            'possible_token_cap': terminal != self.model.generation_config.eos_token_id}
        return self.processor.batch_decode(ids, skip_special_tokens=True)[0].strip()

    def infer(self, path, context, *, progress=None):
        context.check()
        self.synchronize()
        started = time.perf_counter()
        identity = inspect_audio(path)
        chunks = []
        with wave.open(str(secure_path(path)), 'rb') as audio:
            for index, (start, end) in enumerate(windows(identity['samples'])):
                context.check()
                audio.setpos(start)
                waveform = np.frombuffer(audio.readframes(end - start), dtype='<i2').astype(np.float32) / 32768.0
                text = self.decode(waveform, context)
                chunks.append({'start_sample': start, 'end_sample': end, 'text': text,
                               'generation': getattr(self, 'last_decode', None)})
                if progress:
                    progress(index + 1, len(windows(identity['samples'])))
        context.check()
        if digest(path) != identity['audio_sha256']:
            raise DataError('audio changed during inference')
        return {**identity, 'text': ' '.join(c['text'] for c in chunks if c['text']),
                'chunks': chunks, 'inference_seconds': time.perf_counter() - started,
                'config_sha256': self.config.identity(), 'model_revision': LOCK['revision']}


class WhisperAsrService:
    """Step7 callable; ignores predicted intervals for fixed whole-audio baseline.

    No references, Repository, speaker identity, prompts or fabricated word times.
    Lifecycle registration is intentionally the responsibility of a later step.
    """
    def __init__(self, runtime):
        self.runtime = runtime
        self.version = 'whisper-small-' + runtime.config.identity()[:32]

    def __call__(self, recording, speech, context):
        from meettrace_backend.pipeline.contracts import Recognition, RecognizedWord
        context.check()
        if speech.meeting_id != recording.meeting_id or speech.duration_sec != recording.duration_sec:
            raise DataError('ASR predicted interval identity differs')
        result = self.runtime.infer(recording.normalized_path, context)
        quantized = abs(result['duration_sec'] - recording.duration_sec) <= 0.5 / 16000 + 1e-12
        # PreparedAudio rounds with max(1, floor(samples * 16000 / rate + .5)).
        # A sub-sample original therefore has one normalized sample.
        min_one = result['samples'] == 1 and 0 < recording.duration_sec <= 1.5 / 16000
        if (result['audio_sha256'] != recording.normalized_sha256
                or result['samples'] != recording.normalized_samples
                or not (quantized or min_one)):
            raise DataError('ASR recording identity differs')
        context.check()
        return Recognition(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=self.version, words=[RecognizedWord(word_id=f'asr-{i:06d}', text=text)
                for i, text in enumerate(result['text'].split())])
