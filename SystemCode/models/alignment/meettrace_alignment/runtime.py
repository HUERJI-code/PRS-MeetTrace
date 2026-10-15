"""Optional offline Wav2Vec2 acoustic runtime and Step 7 alignment adapter."""
import importlib.metadata
import json
import os
import time
import wave
import numpy as np
from meettrace_asr.runtime import inspect_audio
from meettrace_backend.pipeline.contracts import Recognition, Recording
from meettrace_contracts import SpeechIntervals, Word, WordTimeline
from meettrace_data.io import DataError, digest, secure_path
from .artifacts import validate
from .config import LOCK, POLICY, identity
from .ctc import budget, candidates, targets


def geometry(kernels, strides):
    receptive, stride = 1, 1
    for kernel, step in zip(kernels, strides, strict=True):
        receptive += (kernel-1)*stride
        stride *= step
    return receptive, stride


def acoustic_windows(samples):
    for core_start in range(0, samples, POLICY['core_samples']):
        core_end = min(samples, core_start + POLICY['core_samples'])
        yield (max(0, core_start-POLICY['context_samples']),
               min(samples, core_end+POLICY['context_samples']), core_start, core_end)


def owned_frames(start, end, core_start, core_end):
    count = max(0, (end-start-POLICY['receptive_field'])//POLICY['frame_stride']+1)
    centers = start + (POLICY['receptive_field']-1)/2 + np.arange(count)*POLICY['frame_stride']
    return centers, (centers >= core_start) & (centers < core_end)


class Runtime:
    def __init__(self, context):
        context.check()
        root = validate()
        os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
        if os.environ['CUBLAS_WORKSPACE_CONFIG'] != ':4096:8':
            raise DataError('alignment CUBLAS configuration differs')
        for package, version in {'torch': '2.10.0', 'transformers': '4.57.6',
                                 'safetensors': '0.7.0', 'numpy': '2.3.4'}.items():
            if importlib.metadata.version(package).split('+')[0] != version:
                raise DataError('alignment runtime version differs: ' + package)
        import torch
        from transformers import Wav2Vec2Processor, Wav2Vec2ForCTC
        if not torch.cuda.is_available():
            raise DataError('alignment CUDA unavailable; no implicit CPU fallback')
        self.torch = torch
        torch.manual_seed(0)
        torch.use_deterministic_algorithms(True)
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        self.vocab = json.loads((root / 'vocab.json').read_text(encoding='utf8'))
        self.processor = Wav2Vec2Processor.from_pretrained(root, local_files_only=True)
        self.model, info = Wav2Vec2ForCTC.from_pretrained(root, local_files_only=True,
            use_safetensors=True, dtype=torch.float32, attn_implementation='eager', output_loading_info=True,
            **POLICY['inference_config_overrides'])
        if any(info.get(k) for k in ('missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs')):
            raise DataError('alignment checkpoint loading keys differ')
        self.loading_info = info
        cfg = self.model.config
        self.effective_inference_config = {k:getattr(cfg,k) for k in POLICY['inference_config_overrides']}
        if self.effective_inference_config != POLICY['inference_config_overrides']:
            raise DataError('alignment effective inference configuration differs')
        if (geometry(cfg.conv_kernel, cfg.conv_stride) != (400, 320) or cfg.pad_token_id != 0
                or cfg.vocab_size != 32 or self.processor.feature_extractor.return_attention_mask
                or self.processor.feature_extractor.sampling_rate != 16000):
            raise DataError('alignment model geometry/processor differs')
        self.model = self.model.to('cuda:0').eval()
        context.check()

    def emissions(self, path, samples, context, progress=None):
        probabilities, frame_centers, windows = [], [], []
        self.torch.cuda.synchronize('cuda:0')
        started = time.perf_counter()
        with wave.open(str(secure_path(path)), 'rb') as audio:
            for index, (start, end, lo, hi) in enumerate(acoustic_windows(samples)):
                context.check()
                centers, keep = owned_frames(start, end, lo, hi)
                if not len(centers):
                    continue
                audio.setpos(start)
                raw = audio.readframes(end-start)
                if len(raw) != (end-start)*2:
                    raise DataError('alignment PCM truncated during inference')
                waveform = np.frombuffer(raw, dtype='<i2').astype(np.float32)/32768.0
                features = self.processor(waveform, sampling_rate=16000, return_tensors='pt', padding=False)
                context.check()
                with self.torch.inference_mode():
                    logits = self.model(features.input_values.to('cuda:0', dtype=self.torch.float32)).logits
                    if tuple(logits.shape) != (1, len(centers), 32) or not self.torch.isfinite(logits).all():
                        raise DataError('alignment model emitted invalid logits')
                    result = logits[0].log_softmax(-1).cpu().numpy()
                context.check()
                probabilities.append(result[keep])
                frame_centers.append(centers[keep])
                windows.append({'start_sample': start, 'end_sample': end, 'core_start_sample': lo,
                                'core_end_sample': hi, 'emission_frames': len(centers), 'owned_frames': int(keep.sum())})
                if progress:
                    progress(index+1, len(list(acoustic_windows(samples))))
        self.torch.cuda.synchronize('cuda:0')
        context.check()
        probs = np.concatenate(probabilities) if probabilities else np.empty((0, 32), dtype=np.float32)
        centers = np.concatenate(frame_centers) if frame_centers else np.empty(0)
        expected = max(0, (samples-400)//320+1)
        if len(centers) != expected or not np.array_equal(centers, 199.5+np.arange(expected)*320):
            raise DataError('alignment windows did not preserve the complete global frame grid')
        return probs, centers, {'windows': windows, 'acoustic_seconds': time.perf_counter()-started}


def preflight(recording, speech, recognition, transcript_revision, expected_asr_version, context):
    """Shared identity checks for CLI-before-load and every service invocation."""
    context.check()
    recording = Recording.model_validate_json(recording.model_dump_json())
    recognition = Recognition.model_validate_json(recognition.model_dump_json())
    speech = SpeechIntervals.model_validate_json(speech.model_dump_json())
    if (not isinstance(expected_asr_version,str) or not expected_asr_version.strip()
            or recognition.meeting_id != recording.meeting_id or speech.meeting_id != recording.meeting_id
            or recognition.duration_sec != recording.duration_sec or speech.duration_sec != recording.duration_sec
            or recognition.model_version != expected_asr_version
            or type(transcript_revision) is not int or transcript_revision < 1
            or len({w.word_id for w in recognition.words}) != len(recognition.words)):
        raise DataError('alignment input identity/version/revision differs')
    audio = inspect_audio(recording.normalized_path)
    quantized = abs(audio['duration_sec']-recording.duration_sec) <= 0.5/16000+1e-12
    min_one = audio['samples'] == 1 and 0 < recording.duration_sec <= 1.5/16000
    if (audio['audio_sha256'] != recording.normalized_sha256 or audio['samples'] != recording.normalized_samples
            or not (quantized or min_one)):
        raise DataError('alignment recording PCM identity differs')
    context.check()
    return recording, speech, recognition, audio


class CtcAlignmentService:
    """AlignmentService callable: audio + Recognition only; speech bounds ignored.

    expected_asr_version is explicit to prevent cross-protocol cache reuse. The
    caller registers self.version as Services.versions.alignment. Aligned words
    are heuristic candidates; failed words retain identity/text with null times.
    """
    def __init__(self, runtime, expected_asr_version):
        if not isinstance(expected_asr_version, str) or not expected_asr_version.strip():
            raise DataError('alignment requires an explicit ASR version')
        self.runtime = runtime
        self.expected_asr_version = expected_asr_version
        self.version = 'wav2vec2-ctc-' + identity()[:32]
        self.last_diagnostics = None

    def __call__(self, recording, speech, recognition, transcript_revision, context):
        return self.align(recording, speech, recognition, transcript_revision, context)[0]

    def align(self, recording, speech, recognition, transcript_revision, context, *, progress=None):
        self.last_diagnostics = None
        recording, speech, recognition, audio = preflight(recording,speech,recognition,
            transcript_revision,self.expected_asr_version,context)
        started = time.perf_counter()
        context.check()
        if recognition.words:
            labels, _, _ = targets(recognition.words, self.runtime.vocab)
            frame_count = max(0, (audio['samples']-400)//320+1)
            budget(frame_count, 2*len(labels)+1, POLICY['checkpoint_frames'])
            probs, centers, acoustic = self.runtime.emissions(recording.normalized_path, audio['samples'], context, progress)
            if not np.array_equal(centers, 199.5+np.arange(frame_count)*320):
                raise DataError('alignment runtime frame grid differs from PCM')
            diagnostics, path = candidates(recognition.words, self.runtime.vocab, probs, centers,
                                           recording.duration_sec, context, block=POLICY['checkpoint_frames'])
        else:
            diagnostics, path, acoustic = [], {'best_path_log_score': None, 'frames': 0, 'states': 1}, {'windows': []}
        words = [Word(word_id=d['word_id'], text=d['text'],
                      alignment_status='failed' if d['reasons'] else 'aligned',
                      start_sec=None if d['reasons'] else d['candidate_start_sec'],
                      end_sec=None if d['reasons'] else d['candidate_end_sec']) for d in diagnostics]
        result = WordTimeline(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=recognition.model_version, alignment_version=self.version,
            transcript_revision=transcript_revision, words=words)
        if digest(recording.normalized_path) != recording.normalized_sha256:
            raise DataError('alignment audio changed during inference')
        context.check()
        self.last_diagnostics = {'words': diagnostics, 'ctc': path, **acoustic,
                                 'audio_sha256': recording.normalized_sha256,
                                 'normalized_samples': recording.normalized_samples,
                                 'alignment_seconds': time.perf_counter()-started}
        return result, self.last_diagnostics
