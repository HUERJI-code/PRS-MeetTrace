"""Independent alignment identity; no changes to frozen ASR or public config."""
import json
from pathlib import Path
from meettrace_asr.config import canonical_hash, dataset_path

MODULE = Path(__file__).resolve().parents[1]
LOCK = json.loads((MODULE / 'model.lock.json').read_text(encoding='utf8'))
POLICY = {
    'name': 'wav2vec2-ctc-candidate-v1', 'device': 'cuda:0', 'dtype': 'float32',
    'attention': 'eager', 'core_samples': 416000, 'context_samples': 32000,
    'inference_config_overrides': {'mask_time_prob': 0.0, 'mask_feature_prob': 0.0, 'apply_spec_augment': False},
    'frame_stride': 320, 'receptive_field': 400, 'sample_rate': 16000,
    'time_mapping': 'crop_offset + (RF-1)/2 + frame*stride; cell = center +/- stride/2; clip original duration',
    'normalization': 'ASCII letters uppercase; curly apostrophes to ASCII; strip boundary ASCII punctuation except apostrophe; internal A-Z/apostrophe only; unsupported whole word fails',
    'algorithm': 'global standard CTC Viterbi; blank=0; float64 scores; checkpoint/recompute; ties stay then step1 then step2; terminal blank before label',
    'checkpoint_frames': 512, 'max_states': 100000, 'max_cells': 8000000000,
    'max_dp_bytes': 256 * 1024**2, 'check_every_frames': 16,
    'min_character_geometric_posterior': 0.50, 'min_character_peak_posterior': 0.20,
    'max_character_seconds': 0.50, 'max_word_seconds': 2.0,
    'max_internal_blank_seconds': 0.30,
    'meaning': 'aligned is an acoustic candidate passing heuristics, not proof of spoken word or accurate boundary',
}


def identity():
    return canonical_hash({'policy': POLICY, 'model_lock': LOCK})


def model_path():
    return dataset_path('Dataset/checkpoints/alignment/wav2vec2-base-960h/' + LOCK['revision'])
