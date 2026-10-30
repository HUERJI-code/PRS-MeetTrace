# GPU teammate: MeetTrace VAD RTX 5090 training plan

Date: 2026-10-25. C owns this work; the GPU teammate runs experiments and returns materials, while A/B handle later real-workflow integration. This is a pending plan, not a completed GPU experiment report.

## Goals and priorities

Use the GPU for multiple seeds, moderate capacity increases and augmentation comparisons to check whether current improvements are stable. The current network is tiny; initial CPU training took only tens of seconds. A 5090 may not accelerate such small models; its main value is more controlled experiments, and a larger network cannot compensate for insufficient data.

Existing single-seed dev results: Tiny CNN, 9,025 parameters, F1 89.95%; TCN, 12,769 parameters, F1 94.54%; CNN+GRU, 8,449 parameters, F1 93.66%. These follow development-set selection and are not independent test scores. Prioritize TCN; CRNN still falsely detects digitally silent input, so retain it initially as a comparison.

## 1. Materials to obtain from C before starting

Update: best TCN/CRNN weights and trainable network definitions are authorized for Git delivery; see [candidate model instructions](../SystemCode/models/vad/candidates/README.md). Teammates can load them for inference or continued training without waiting for original `.pt` files. Complete training drivers, data and per-run records remain outside Git. Reproducing original training requires these local research materials at the same repository-relative paths:

- `SystemCode/experiments/vad/train_local_v2.py`: fixed features, data loading, training and scoring logic.
- `SystemCode/experiments/vad/compare_context.py`: TCN/CRNN architectures and CPU experiment entry point.
- `SystemCode/experiments/vad/report_context.py`: checkpoint review and reporting logic.
- Config/results/checkpoints in `Dataset/local-research/vad/context-tcn/`, `context-crnn/` and `neural-v2/` as baselines; other intermediate checkpoints need not be transferred.
- A's frozen shared data manifests, standard train/dev audio and references, verified according to `SystemCode/data/README.md`. Do not copy audio without indices/source hashes.

C generates a SHA256 manifest when sharing. The GPU teammate checks every item on receipt and records the repository commit. Current scripts explicitly use CPU; **installing CUDA alone does not establish GPU training**. Section 3 adaptation is required before running, and may be implemented by the GPU teammate or their coding agent.

## 2. Independent GPU environment

Linux x86_64 is recommended; Windows is usable with separately recorded versions. Use a separate Python 3.11 virtual environment without overwriting the project backend environment.

RTX 5090 is Blackwell; use a CUDA build supporting its architecture, avoiding old cu121/cu126 builds. Official PyTorch 2.10.0 cu128 wheels align with C's current PyTorch major version. References: [official PyTorch installation history](https://pytorch.org/get-started/previous-versions/), [official PyTorch forum 5090 support discussion](https://discuss.pytorch.org/t/pytorch-support-for-nvidia-rtx-5090/221612). The driver must support that runtime; check official NVIDIA driver documentation before installation. The CUDA value shown by `nvidia-smi` alone does not establish PyTorch usability.

Run from the repository root:

```bash
python -m venv .venv-vad-gpu
```

Linux: `source .venv-vad-gpu/bin/activate`; Windows PowerShell: `.\.venv-vad-gpu\Scripts\Activate.ps1`.

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pip install torch==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip check
nvidia-smi
```

This experiment does not require torchvision/torchaudio. Save the following in the local research directory and run it to verify actual GPU backpropagation, beyond is_available:

```python
import torch
assert torch.cuda.is_available(), 'CUDA unavailable'
print(torch.__version__, torch.version.cuda)
print(torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))
print(torch.cuda.get_arch_list())
m = torch.nn.Conv1d(40, 24, 3, padding=1).cuda()
x = torch.randn(4, 40, 512, device='cuda')
m(x).square().mean().backward()
torch.cuda.synchronize()
assert all(torch.isfinite(p.grad).all() for p in m.parameters())
print('GPU convolution forward/backward passed')
```

On failure, inspect driver, wheel and virtual environment first; do not silently fall back to CPU. On success, save `pip freeze`, OS, GPU model, driver, CUDA/cuDNN and PyTorch versions.

## 3. Required GPU training entry adaptation

Create ignored `SystemCode/experiments/vad/train_gpu.py`, reusing existing features/labels/scoring without modifying production runners. Implement/validate model, seed, epochs, device, batch-size, width, dilations, augmentation and output parameters. This file is not implemented yet; these are implementation requirements, not immediately runnable commands.

1. Put model, inputs, labels, masks and BCE pos_weight on the same device; use `detach().cpu()` before evaluation conversion to NumPy. Seed Python/NumPy/Torch/CUDA.
2. Use FP32 as the first-stage baseline; fix TF32 settings and disable cuDNN benchmark. Enable deterministic mode, setting `CUBLAS_WORKSPACE_CONFIG=:4096:8` before startup if needed. Explicitly record unsupported operations without silently ignoring determinism errors. CPU/GPU bitwise equality is not required.
3. Compute TCN halo from dilations (sum of dilations for three-tap convolutions); distinguish real frames/padding during training/validation. Reset CRNN state every 512 frames, matching original experiments.
4. Give each run a separate directory, refusing to overwrite old experiments. Save complete configuration, data manifest hashes, script hashes, environment, per-epoch loss and all threshold metrics.
5. Save CPU state_dict, train-only mean/std, architecture, seed, threshold, best epoch and hashes in checkpoints so C can review on CPU. If resuming is supported, also save optimizer/random states.
6. Call `torch.cuda.synchronize()` around timing; report feature preparation, training, validation and inference durations separately and peak allocated/reserved GPU memory. Start with num_workers=0 to avoid Windows multiprocessing differences; record later throughput optimization separately.
7. BF16 is an optional speed experiment only, using autocast after confirming support; do not mix precision changes into architecture comparisons. Do not use FP8, torch.compile or multiple GPUs yet.

First check output shapes, finite loss/gradients and padding masks with a small batch. Then load the old TCN checkpoint and compare maximum CPU/GPU prediction error and count threshold-flipped frames. Explain differences rather than directly reusing old results.

## 4. Fixed data and experiment matrix

Train: ES2002/ES2005 a–d; dev: ES2011a–d. Keep test ES2004 sealed; do not inspect it or use it for threshold/architecture selection. Do not randomly split frames and leak the same meeting across splits.

All runs retain 40-dimensional log-Mel, non-overlapping 20 ms frames, train-only normalization, 512-frame training blocks, batch32, Adam lr0.001, original weighted BCE and threshold grid. Reference labels are the union of lexical transcriber segments, including internal pauses; do not claim precise phoneme boundaries.

| Stage | Experiment | Count/budget | Question |
| --- | --- | --- | --- |
| G0 Environment/reproduction | Original Tiny CNN, TCN24, CRNN24 | Once each, seed20261024, 6 epochs, FP32 | Can GPU implementation reproduce existing trends, without demanding identical scores? |
| G1 Stability, highest priority | Same three networks | seeds20261024/25/26, 6 epochs each; reuse G0 for 9 total runs | Is TCN improvement stable across seeds? |
| G2 Capacity ablation | TCN48 and TCN96; fixed dilations1/2/4/8/16 | 3 seeds each, 6 epochs/run, 6 runs total | Do more channels help or simply overfit? |
| G3 Training length/augmentation | Architecture selected by mean from G1/G2: no augmentation vs augmentation | 3 seeds/group, at most 30 epochs/run, 6 runs total | Do longer training and augmentation each help? |
| G4 Optional context ablation | Current preferred width, dilations1/2/4/8/16/32 versus original context | 3 seeds/group, 6 epochs, 6 runs total | Does longer context help? Rerun the control with equal budget |

Both G3 groups use the same early stopping: at least six epochs, then stop after five consecutive epochs without improved best dev F1, at most 30; retain the best checkpoint. G0–G2 always run six epochs without early stopping. Run G4 only after G1 completes and time permits; do not add broad Transformer searches.

G3 augmentation is a single predefined candidate: apply uniformly sampled [-6,+6] dB waveform gain with probability 0.5, and independently add synthetic white noise at 15–30 dB SNR with probability 0.5. Calibrate noise from training-block power; skip noise explicitly and record all-zero blocks instead of computing SNR from zero power. Keep waveforms float, record the fraction outside [-1,1], and do not clip implicitly. Recompute the same log-Mel features using original train-only statistics. Never augment validation or extract noise from dev/test. This is not a sufficient simulation of real distant noise; if effective, separately ablate gain/noise afterward.

## 5. Selection and stopping

Within a run, rank by dev micro F1, Recall, lower threshold, then earlier epoch. Across model groups, report three-seed mean, sample standard deviation, every seed and every meeting, rather than choosing only the best seed. Rank by mean F1 first; differences below 0.3 percentage points are engineering ties, favoring higher recall and lighter CPU inference. This is a predefined decision rule, not a significance test.

Save Precision/Recall/F1, TP/FP/FN/TN, per-meeting metrics, parameter count, CPU inference duration, peak GPU memory and failures. Also report speech-frame recall/sample count by dev reference interval duration (≤0.5 seconds, 0.5–1 second, >1 second); these “short segments” are not manually verified short responses.

Regress digitally silent input (10 seconds and cross-block lengths), tail frames, speech after long silence and chunk boundaries. Speech intervals must never exceed bounds or reset time. Report augmentation that improves F1 but reduces short-segment recall. Evaluate test once only after the team freezes models/thresholds; do not tune after viewing test results.

## 6. GPU time and memory schedule

Initially reserve only 30 minutes for environment checks and measured G0 runs; installation/data transfer may take extra time, with no guarantee of finishing within 30 minutes. Measure peak memory with batch32 first; nominal 32 GB VRAM does not imply any configuration will fit. Retain OOM failure logs. Adjust batches consistently across groups and label new settings; changing one model's batch alone is not a strict comparison.

Initial suggested compute budget: two hours excluding downloads/installation. Complete G1 first, then G2/G3; G4 is optional. Estimate later budgets from measured G0 epoch/dev scoring time: expected epochs across all runs × measured per-epoch time, plus feature preparation/validation/saving, with 30% contingency. This is a scheduling cap, not measured 5090 runtime. With low GPU utilization, check CPU features/data loading before blindly expanding models to fill the GPU.

## 7. Materials to return to C

Store every run in `Dataset/local-research/vad/gpu-5090/<run_id>/`:

```text
config.json             # All settings, splits, manifest/script hashes
metrics.jsonl           # Per-epoch training loss and complete dev threshold evaluation
result.json             # Best epoch/threshold, aggregate/per-meeting counts
best.pt                 # CPU-loadable weights and normalization statistics
verification.json       # Silence, boundaries, CPU/GPU differences, short-segment recall
runtime.json            # Environment, GPU/CPU durations and peak GPU memory
stdout.log              # Failure reasons; retain failed runs
SHA256SUMS              # Delivery file checksums
```

Also include `comparison.csv` (one row/run) and `README.md` (actual commands, reproduction steps, unfinished items and conclusions). Exclude secrets and raw-audio copies. Deliver experiment packages through the team's agreed file channel; do not push weights/per-run experiments to GitHub. This plan may be included in repository collaboration materials.

After receipt, C reloads weights and recomputes dev results, verifies CPU deployment cost, then implements candidate runners and version locks. A/B integrate real ASR/speakers. Do not overwrite existing `runtime.npz` or modify `model.lock.json`. This delivery is only a training plan; no teammate machine was accessed, data transferred or 5090 task run.
