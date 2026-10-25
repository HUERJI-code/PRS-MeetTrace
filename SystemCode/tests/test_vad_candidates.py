"""Optional PyTorch checks for shared experimental candidate bundles."""
import importlib.util
from pathlib import Path
import sys
import numpy as np
import pytest

torch = pytest.importorskip('torch')
HERE = Path(__file__).resolve().parents[1] / 'models/vad/candidates'
spec = importlib.util.spec_from_file_location('vad_candidate_inference', HERE / 'inference.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

@pytest.mark.parametrize('name', ['tcn', 'crnn'])
def test_bundle_load_and_trainable_gradients(name):
    torch.set_num_threads(2)
    model, mean, std, metadata = module.load_candidate(name)
    assert mean.shape == std.shape == (40,)
    assert sum(p.numel() for p in model.parameters()) == metadata['parameters']
    y = model(torch.zeros(2, 40, 64))
    assert y.shape == (2, 64)
    y.square().mean().backward()
    assert all(torch.isfinite(p.grad).all() for p in model.parameters())

def test_tcn_chunk_halo_matches_full_pass():
    model, _, _, _ = module.load_candidate('tcn')
    x = np.random.default_rng(8).normal(size=(4201,40)).astype(np.float32)
    with torch.inference_mode():
        expected = model(torch.from_numpy(x.T.copy())[None]).sigmoid()[0].numpy()
    np.testing.assert_allclose(module.predict(model,x,'tcn'), expected, atol=1e-6, rtol=1e-5)
