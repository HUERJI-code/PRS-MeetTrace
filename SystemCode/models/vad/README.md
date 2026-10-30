# Lightweight VAD model owned by C

C's VAD service has been delivered independently. A's unpublished local candidate initially calls it on CPU and needs the selected runtime.npz. Reference VAD does not substitute for acceptance with real predictions. See [processing routes, prerequisites and validation scope](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

C1 provides shared-label export, an energy-threshold baseline, development threshold selection and consistent frame scoring. Real AMI train/development labels and the energy baseline were evaluated; initial lightweight CNN training and development selection were completed locally. The explicit HTTP lifecycle and real downstream services are connected and have passed limited functional checks. Broader quality evaluation is separate; test data was not used for selection or scoring at this stage. The runtime reuses the backend's pinned NumPy dependency; training and export use optional local PyTorch. Python 3.11+ is required.

## Data and scoring

Use `SharedDataset` from the [shared data module](../../data/README.md): train ES2002/ES2005, development ES2011, test ES2004, retaining a/b/c/d in every series. The shared reader verifies hashes, provenance and splits for audio and references. Do not randomly repartition frames. Cloning does not include Dataset; prepare the shared data first.

- Input: 16 kHz mono PCM16, at most 3600 seconds, preserving the original recording timeline.
- Frames: 320 samples (20 ms) with a 320-sample stride, without overlap. Retain a partial final frame.
- Labels: Check whether the center of each frame's actual time span falls in a half-open `vad_reference_union` interval. References are the union of transcriber segments containing lexical content, including within-segment pauses and excluding purely nonlexical segments. They are not exact phoneme boundaries. Use the actual final-frame length for its center.
- Energy: Divide PCM by 32768, compute mean-square power and convert to `10*log10(power)` dBFS. Digital silence is negative infinity. Prediction reads waveforms, not reference labels.
- Prediction: A frame is speech when its energy meets or exceeds the threshold. Merge adjacent speech frames; apply no smoothing, gap filling or minimum-duration filtering. Clip interval endpoints to the true sample count. Silence returns an empty list. Replies shorter than 20 ms can be missed and need later analysis.
- Scoring: Count TP/FP/FN/TN per frame, weighting all frames equally, including the final frame. Report per-meeting metrics and micro Precision/Recall/F1 from pooled counts, rather than averaging meeting F1 values. A zero denominator produces null while retaining raw counts.
- Development grid: -100 to -10 dBFS in steps of 2. Break ties by micro F1, then Recall, then the lower threshold. The first -60 to -10 dBFS grid selected its lower boundary, so the range was expanded and the first run retained. Test data does not participate in selection.

## Commands

Run from the repository root after installing backend requirements-ci.txt. The entry point also works from other directories; relative paths always resolve from the repository. Outputs must be inside ignored Dataset. These commands do not download data automatically.

```bash
python SystemCode/models/vad/run.py labels --split train --output Dataset/local-research/vad/train-labels.json
python SystemCode/models/vad/run.py labels --split dev --output Dataset/local-research/vad/dev-labels.json
python SystemCode/models/vad/run.py tune --split dev --output Dataset/local-research/vad/energy-selection.json
python SystemCode/models/vad/run.py evaluate --split dev --selection Dataset/local-research/vad/energy-selection.json --output Dataset/local-research/vad/energy-dev.json
```

Run final test evaluation only after freezing the model and threshold:

```bash
python SystemCode/models/vad/run.py evaluate --split test --allow-test --selection Dataset/local-research/vad/energy-selection.json --output Dataset/local-research/vad/energy-test.json
```

`labels` permits only train/dev; `tune` permits only dev. Evaluation validates the selection's split, manifest and frame policy, then reuses the fixed threshold. The explicit test flag does not authorize further tuning after inspecting test results. Label files include meeting, series, split, audio hash, sample count, binary labels and class counts; frame i starts at i*320. Evaluation files include threshold, policy, audio hash, intervals on the original timeline and metrics, without recordings or transcript text. Outputs are immutable: identical results can be reused; different configurations need new filenames.

## Verification and handoff

```bash
python -m pytest SystemCode/tests/test_vad_baseline.py -q
```

Tests use original PCM and small shared-data XML fixtures, covering silence, short speech, timing after long silence, final frames, half-open intervals, invalid audio, metric denominators, shared splits, development selection, test restrictions and CLI calls from another directory. They do not download AMI, train models or call a summary API. Synthetic tests are functional checks rather than real performance measurements.

C2 locally trained a 9,025-parameter CNN with the same labels and scoring, selecting a candidate on development data. It uses 40-dimensional log-Mel features, training-only normalization, a fixed random seed and six epochs. The candidate is in `Dataset/checkpoints/vad/cnn-v2/`; `model-guarded.json` describes its digital-silence rule. Boundary false positives from the original network on digital silence were recorded. Local inference forces all-zero PCM frames to silence, with development metrics checked to be unchanged. Downstream joint testing was pending at this stage, so these results were not final test results.

Experiments and per-round results remain in `Dataset/local-research/vad/` and `SystemCode/experiments/`; weights reside in `Dataset/checkpoints/vad/`. Selected-model runtime code and necessary regression tests are tracked. The service follows the [orchestration protocol](../../backend/meettrace_backend/pipeline/README.md), implementing `VadService(Recording, Context) -> SpeechIntervals`, declaring its version and supporting cancellation. `run.py` remains the independent baseline tool. `run_inference.py` and `meettrace_vad.runtime.build_service` provide real candidate inference. See the [service handoff](HANDOFF.md) for model loading, version registration, A/B integration, cancellation and limits. A handles the HTTP lifecycle.

Local macOS shared-data preparation used an experimental adapter with the same decoder and passed the existing validate checks. The production audio worker's Linux/Windows support is unchanged; the local adapter does not provide process-level memory or deadline enforcement.

2026-10-27: `meettrace_vad.tcn_runtime.build_service` now supplies the public VadService and a registerable version, fixing TCN epoch 6, threshold 0.075 and internal 0.5-second short-segment filtering. It uses PyTorch. Installation and A's assembly instructions are in the [service handoff](HANDOFF.md#tcn-service-wrapper-added-on-2026-10-27).
