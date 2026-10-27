"""Pinned TCN VadService; optional PyTorch, no download or fallback."""
import hashlib
import io
import json
from pathlib import Path

import numpy as np

from .runtime import LOCK, NumpyVadService
from .postprocessing import Postprocessing, PostprocessedVadService


def load_weights(path, expected_sha256, device='cpu'):
    import torch
    from .tcn_model import TCN

    if device not in ('cpu', 'cuda'):
        raise ValueError('TCN device must be cpu or cuda')
    with Path(path).open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('TCN model checksum or size mismatch')
    model = TCN()
    expected = model.state_dict()
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        if set(data.files) != set(expected) | {'mean', 'std'}:
            raise ValueError('TCN model arrays mismatch')
        arrays = {key: data[key].copy() for key in data.files}
    for key, value in arrays.items():
        shape = tuple(expected[key].shape) if key in expected else (40,)
        if value.shape != shape or value.dtype != np.float32 or not np.isfinite(value).all():
            raise ValueError('Invalid TCN model array')
    if (arrays['std'] < 1e-5).any():
        raise ValueError('Invalid TCN normalization scale')
    model.load_state_dict({key: torch.from_numpy(arrays[key]) for key in expected}, strict=True)
    model.to(device).eval()
    return model, arrays['mean'], arrays['std']


class TcnVadService(NumpyVadService):
    """Reuse verified audio reader, with TCN's 31-frame context and no zero guard."""
    halo = 31

    def __init__(self, model, mean, std, version, threshold):
        super().__init__({}, version, threshold)
        self.model, self.mean, self.std = model, mean, std

    def predict_frames(self, values, zero, context):
        import torch
        context.check()
        x = ((values - self.mean) / self.std).astype(np.float32)
        device = next(self.model.parameters()).device
        with torch.inference_mode():
            tensor = torch.from_numpy(x.T.copy())[None].to(device)
            p = self.model(tensor).sigmoid()[0].cpu().numpy()
        context.check()
        if p.shape != (len(values),) or not np.isfinite(p).all():
            raise ValueError('Invalid TCN predictions')
        return p >= self.threshold


def build_service(model_path=None, *, device='cpu'):
    """Construct the frozen TCN + minimum-0.5s policy, including its public version."""
    lock = json.loads(LOCK.read_text(encoding='utf-8'))['tcn']
    policy = Postprocessing(**lock['postprocessing'])
    version = f"vad-tcn-e{lock['epoch']}-{lock['sha256'][:12]}"
    if policy.version(version) != lock['model_version']:
        raise ValueError('TCN policy/version mismatch')
    path = Path(model_path) if model_path is not None else LOCK.parent / lock['file']
    model, mean, std = load_weights(path, lock['sha256'], device)
    return PostprocessedVadService(TcnVadService(model, mean, std, version, lock['threshold']), policy)
