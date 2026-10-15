"""Explicit opt-in native timestamp seeking; legacy Config/Runtime stay frozen."""
from .config import canonical_hash
from .runtime import Runtime, WhisperAsrService

POLICY = {'name': 'native-timestamp-seek-v1', 'outer_chunk_samples': 480000,
          'return_timestamps': True, 'return_segments': True,
          'condition_on_prev_tokens': False,
          'text': 'Whisper aggregate sequences, skip special tokens, strip; join outer windows with spaces',
          'timing': 'native coarse segment predictions only; no word times; out-of-input predictions retained and flagged'}


def identity(config):
    return canonical_hash({'legacy_config_sha256': config.identity(), 'policy': POLICY})


class NativeRuntime(Runtime):
    """Same 30-second PCM coverage, one frozen native timestamp/seek policy."""
    def decode(self, waveform, context):
        context.check()
        if not 0 < len(waveform) <= 480000:
            raise ValueError('native decode requires 1..480000 samples; use infer for full recordings')
        features = self.processor(waveform, sampling_rate=16000, return_tensors='pt', return_attention_mask=True)
        base = self.StoppingCriteria

        class Check(base):
            def __call__(self, input_ids, scores, **kwargs):
                context.check()
                return False

        with self.torch.inference_mode():
            output = self.model.generate(
                features.input_features.to(self.config.device, dtype=self.dtype),
                attention_mask=features.attention_mask.to(self.config.device),
                language='english', task='transcribe', do_sample=False, num_beams=1,
                max_new_tokens=440, return_timestamps=True, return_segments=True,
                condition_on_prev_tokens=False, temperature=0.0, return_dict_in_generate=True,
                stopping_criteria=self.StoppingCriteriaList([Check()]))
        self.synchronize()
        context.check()
        calls, seen, segments = [], set(), []
        for segment in output['segments'][0]:
            raw = segment['result']
            # Multiple timestamp segments can share one underlying raw generation.
            if id(raw) not in seen:
                seen.add(id(raw))
                ids = raw['sequences'].tolist()
                ended = bool(ids and ids[-1] == self.model.generation_config.eos_token_id)
                calls.append({'raw_token_ids': ids, 'token_sequence_length': len(ids),
                              'ended_with_eos': ended, 'possible_token_cap': not ended})
            start, end = float(segment['start']), float(segment['end'])
            segments.append({'start_sec_relative_to_chunk': start, 'end_sec_relative_to_chunk': end,
                             'outside_input': start < 0 or end > len(waveform)/16000,
                             'text': self.processor.tokenizer.decode(segment['tokens'], skip_special_tokens=True)})
        self.last_decode = {'policy': POLICY['name'], 'raw_generation_calls': calls,
                            'segments': segments, 'ended_with_eos': all(c['ended_with_eos'] for c in calls) if calls else None,
                            'possible_token_cap': any(c['possible_token_cap'] for c in calls)}
        return self.processor.batch_decode(output['sequences'], skip_special_tokens=True)[0].strip()

    def infer(self, path, context, *, progress=None):
        value = super().infer(path, context, progress=progress)
        value.update(legacy_config_sha256=self.config.identity(), config_sha256=identity(self.config), inference_policy=POLICY)
        return value


class NativeWhisperAsrService(WhisperAsrService):
    """Opt-in Recognition adapter; native segment times never become word times."""
    def __init__(self, runtime):
        if not isinstance(runtime, NativeRuntime):
            raise TypeError('native adapter requires NativeRuntime')
        super().__init__(runtime)
        self.version = 'whisper-small-native-' + identity(runtime.config)[:24]
