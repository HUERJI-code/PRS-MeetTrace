"""Standalone experimental weights; not registered in the production pipeline."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import wave
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / 'SystemCode/backend')]
from models import TCN, CRNN
from meettrace_vad.runtime import features
from meettrace_vad.core import intervals_from_frames
from meettrace_vad.postprocessing import Postprocessing, postprocess
from meettrace_contracts import SpeechIntervals


def load_candidate(name, device='cpu'):
    """Return a trainable model, train-only normalization, and frozen metadata."""
    if name not in ('tcn', 'crnn'):
        raise ValueError('Unknown candidate')
    meta = json.loads((HERE / 'manifest.json').read_text())[name]
    model = TCN() if name == 'tcn' else CRNN()
    raw = (HERE / meta['file']).read_bytes()
    if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != meta['sha256']:
        raise ValueError('Candidate checksum mismatch')
    expected = model.state_dict()
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        if set(data.files) != set(expected) | {'mean', 'std'}:
            raise ValueError('Unexpected model arrays')
        arrays = {k: data[k].copy() for k in data.files}
    for key, value in arrays.items():
        shape = tuple(expected[key].shape) if key in expected else (40,)
        if value.shape != shape or value.dtype != np.float32 or not np.isfinite(value).all():
            raise ValueError('Invalid model array')
    if (arrays['std'] < 1e-5).any():
        raise ValueError('Invalid normalization')
    model.load_state_dict({k: torch.from_numpy(arrays[k]) for k in expected}, strict=True)
    model.to(device).eval()
    return model, arrays['mean'], arrays['std'], meta


@torch.inference_mode()
def predict(model, x, name):
    device = next(model.parameters()).device
    block, halo = (4096, 31) if name == 'tcn' else (512, 0)
    result = []
    model.eval()
    for start in range(0, len(x), block):
        end = min(start + block, len(x))
        lo, hi = max(0, start - halo), min(len(x), end + halo)
        tensor = torch.from_numpy(x[lo:hi].T.copy())[None].to(device)
        p = model(tensor).sigmoid()[0].cpu().numpy()
        result.append(p[start-lo:end-lo])
    return np.concatenate(result) if result else np.empty(0, dtype=np.float32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=['tcn', 'crnn'], required=True)
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--device', choices=['cpu', 'cuda'], default='cpu')
    parser.add_argument('--meeting-id', help='Emit public SpeechIntervals JSON for this meeting')
    parser.add_argument('--median-frames', type=int, default=1)
    parser.add_argument('--max-gap-sec', type=float, default=0.0)
    parser.add_argument('--min-speech-sec', type=float, default=0.0)
    args = parser.parse_args()
    config = Postprocessing(args.median_frames, args.max_gap_sec, args.min_speech_sec)
    model, mean, std, meta = load_candidate(args.model, args.device)
    with wave.open(str(args.audio), 'rb') as stream:
        total = stream.getnframes()
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth(), stream.getcomptype()) != (16000, 1, 2, 'NONE'):
            raise ValueError('Expected 16 kHz mono PCM16 WAV')
        if not 0 < total <= 16000 * 3600:
            raise ValueError('Audio must be nonempty and at most one hour')
        values = []
        for start in range(0, total, 4096 * 320):
            count = min(4096 * 320, total-start)
            raw = stream.readframes(count)
            if len(raw) != count * 2:
                raise ValueError('Truncated audio')
            x, _ = features(np.frombuffer(raw, dtype='<i2'))
            values.append(x)
    x = np.concatenate(values)
    p = predict(model, ((x-mean)/std).astype(np.float32), args.model)
    labels = postprocess(p >= meta['threshold'], total, config)
    version = config.version(f"vad-{args.model}-e{meta['epoch']}-{meta['sha256'][:12]}")
    intervals = intervals_from_frames(labels, total)
    if args.meeting_id:
        print(SpeechIntervals(meeting_id=args.meeting_id, duration_sec=total/16000,
                              model_version=version, intervals=intervals).model_dump_json())
        return
    print(json.dumps({'model_version': version, 'experimental': True, 'model': args.model, 'weights_sha256': meta['sha256'],
                      'threshold': meta['threshold'], 'duration_sec': total/16000,
                      'intervals': intervals}))


if __name__ == '__main__':
    main()
