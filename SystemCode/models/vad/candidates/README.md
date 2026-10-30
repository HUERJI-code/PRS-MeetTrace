# C experimental VAD weights: TCN and CNN+GRU

2026-10-25: the user explicitly authorized sharing both experimental models with teammates. These small NumPy bundles contain every tensor from the selected epoch-6 PyTorch checkpoints, including train-only mean/std. Conversion is lossless; no pickle, local experiment imports, or downloads are needed. This is not a promotion to the production pipeline.

| Model | File | Parameters | Threshold | Dev F1 (single seed) |
| --- | --- | ---: | ---: | ---: |
| Residual TCN, width24, dilations1/2/4/8/16 | `tcn.npz` | 12,769 | 0.075 | 94.54% |
| CNN24 + unidirectional GRU24 | `crnn.npz` | 8,449 | 0.1 | 93.66% |

[manifest.json](manifest.json) records SHA256, original checkpoint SHA256, epoch and training configuration. The configuration's CPU device records the original training environment; it does not prevent loading onto CUDA. Train is ES2002/ES2005 a-d; dev ES2011 a-d; test was not used. These are dev-selected, single-seed results, not independent test scores.

## Install and infer

From the repository root, activate an isolated environment and install the backend requirements. The candidate scripts additionally require PyTorch 2.10.0. For CPU:

```bash
python -m pip install -r SystemCode/backend/requirements.txt
python -m pip install torch==2.10.0 --index-url https://download.pytorch.org/whl/cpu
python SystemCode/models/vad/candidates/inference.py --model tcn --audio path/to/standard.wav
python SystemCode/models/vad/candidates/inference.py --model crnn --audio path/to/standard.wav
```

For RTX5090, use the cu128 build instead of the CPU build, then add `--device cuda`; see the [GPU handoff](../../../../Miscellaneous/C_VAD_RTX5090_TRAINING_HANDOFF.md). No GPU execution has been verified on C's macOS host.

Input must be nonempty 16kHz mono PCM16 WAV, at most one hour. Output is explicitly experimental JSON with original-time speech intervals; it is not the production SpeechIntervals DTO. This offline tool retains all log-Mel features in memory and has no pipeline cancellation/deadline adapter.

TCN inference preserves a31-frame halo around4096-frame blocks. CRNN resets state every512 frames, matching the original experiment. Neither is strictly causal. No smoothing or digital-zero guard is applied: the CRNN selected model classified41/500 frames of10-second digital silence as speech. TCN classified0/500. These limitations are intentional so that inference matches the recorded experiment.

## Load for fine-tuning or export a conventional checkpoint

Run this Python code from the repository root:

```python
import sys
from pathlib import Path
import torch
sys.path.insert(0, 'SystemCode/models/vad/candidates')
from inference import load_candidate

model, mean, std, metadata = load_candidate('tcn', device='cpu')
# Use 'crnn' for CNN+GRU, and device='cuda' on a validated GPU host.
model.train()
optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
# Normalize features with (x - mean) / std. Never fit normalization on dev/test.
# Add the supervised training loop described in the GPU handoff.

out = Path('Dataset/checkpoints/vad/shared-tcn.pt')
out.parent.mkdir(parents=True, exist_ok=True)
assert not out.exists(), 'Choose a new output path instead of overwriting'
torch.save({
    'state_dict': {k: v.detach().cpu() for k, v in model.state_dict().items()},
    'mean': torch.from_numpy(mean), 'std': torch.from_numpy(std),
    'threshold': metadata['threshold'], 'epoch': metadata['epoch'],
    'config': metadata['config'],
}, out)
```

The original checkpoints did not include optimizer or RNG state. This supports fine-tuning from selected weights, not exact continuation of the original optimizer trajectory. The complete GPU training driver is still a planned adaptation; this delivery provides model definitions, loading, weights and standalone inference.

The original Tiny CNN NumPy runtime is separately supplied in [bundle](../bundle/README.md). Do not feed these TCN/CRNN archives into its build_service or overwrite its model.lock.json.

2026-10-27: TCN now also has a pinned public VadService, with internal minimum
0.5-second speech filtering and cooperative cancellation. See [service handoff](../HANDOFF.md#tcn-service-wrapper-added-on-2026-10-27).
The standalone CLI remains available for explicit comparisons; its default is still unfiltered.
