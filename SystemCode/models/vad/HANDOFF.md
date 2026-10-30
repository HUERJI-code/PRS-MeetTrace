# C to A/B VAD candidate service handoff

This interface supports the original pipeline and A's unpublished local turn/segment candidate. At this handoff, missing B/C assets still blocked the candidate's real end-to-end validation. See [processing routes, prerequisites and validation scope](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

## Available service

`meettrace_vad.runtime.build_service(model_path)` returns a callable implementing `VadService(Recording, Context) -> SpeechIntervals`. Register `service.version`, `vad-tinycnn-v2-e6-t0.15-zero-v1`, as `Services.versions.vad`. The service reads only the normalized audio in `Recording`, not AMI labels, the true speaker count or transcripts.

Runtime dependencies are the backend's existing NumPy and public contracts; PyTorch, CUDA and network downloads are unnecessary. PyTorch 2.10.0 is needed only to re-export a local training checkpoint. CPU inference uses fixed 20 ms frames, 40-dimensional log-Mel features, training-set normalization, a 9,025-parameter CNN and threshold 0.15. All-zero PCM frames are forced to silence. No smoothing, gap filling or minimum-duration filtering is applied.

## Model files

On 2026-10-25, the user authorized including inference weights in the repository; see the [bundle instructions](bundle/README.md). Load `SystemCode/models/vad/bundle/runtime.npz` directly, or copy it to the existing local path:

- `Dataset/checkpoints/vad/cnn-v2/runtime.npz`
- SHA256: `20a3649c85e75b8a38c14fd041fe4c4e5c8b11c7aed209803040457b74c6e0a5`

[model.lock.json](model.lock.json) fixes the version, weight checksum, source checkpoint and threshold. Missing files, incorrect hashes and invalid arrays fail explicitly; initialization does not fall back to a mock or energy baseline. To re-export, install PyTorch 2.10.0 and use C's `model.pt`:

```bash
python SystemCode/models/vad/export_model.py --checkpoint Dataset/checkpoints/vad/cnn-v2/model.pt --output Dataset/checkpoints/vad/cnn-v2/runtime.npz
```

The exporter checks both checkpoint and output hashes and refuses to overwrite different content. The original checkpoint SHA256 is `a52400964337e097a03a040f59fccb2f6555af0fcad79f6fbb4daebfb645fea1`.

## A registers the service

Add `SystemCode/models/vad` and `SystemCode/backend` to the Python import path. Load once during application initialization and reuse the read-only model. Here, `real_services` is A's assembled set of six real services:

```python
from dataclasses import replace
from pathlib import Path
from meettrace_vad.runtime import build_service

vad = build_service(Path('Dataset/checkpoints/vad/cnn-v2/runtime.npz'))
services = replace(
    real_services,
    vad=vad,
    versions=real_services.versions.model_copy(update={'vad': vad.version}),
)
```

Relative model paths resolve from the process working directory; applications should use their repository-path configuration. Do not mix this real version into a `demo=True` mock service set. This handoff did not modify `create_app`, HTTP workers, the database or health; A handles the full model lifecycle.

## B consumes predicted intervals

Receive `SpeechIntervals` from A's orchestration, using seconds on the original recording timeline. For standalone tests, call `speech = vad(recording, context)` and pass the result to the existing speaker service. Intervals are ordered, non-overlapping and within the recording. No speech produces `intervals=[]`; adjacent positive frames merge. A partial final frame keeps its actual endpoint. Removing silence never resets timestamps.

## Standalone audio inference

Input must be a prepared 16 kHz mono PCM16 WAV; this entry point does not decode uploaded containers. Path arguments resolve from the caller's working directory, and the script can be invoked from any directory.

```bash
python SystemCode/models/vad/run_inference.py --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --model Dataset/checkpoints/vad/cnn-v2/runtime.npz --meeting-id ES2011a
```

Standard output contains public `SpeechIntervals` JSON. Failures return a nonzero exit code rather than a successful-looking result. `--timeout` defaults to 120 seconds, with allowed range (0,120].

## Validation and resource limits

- Validate Recording identity, sample count/duration, WAV header and full audio SHA256 using the same open file for validation and decoding.
- Support at most 3600 seconds with bounded input size. Process 4096-frame blocks with four context frames instead of loading features for the entire meeting.
- Call `context.check()` during hashing and between inference blocks and network layers.
- Cancellation and deadlines are cooperative; they cannot interrupt an individual NumPy/BLAS operation. There is no separate process-memory limit.
- Weights are read-only NumPy arrays. The service changes no global thread counts and makes no network requests or state/database writes.
- All final intervals on the four development meetings matched the original PyTorch model. Test meetings were not evaluated in this handoff.
- The candidate was selected by development F1. It reduced false positives relative to the energy baseline but also reduced recall. Downstream ASR/speaker checks should examine missed short replies.
- All-zero digital silence was verified to produce no intervals; low-energy noise needs separate evaluation.

## Verification commands

```bash
python -m pytest SystemCode/tests/test_vad_service.py SystemCode/tests/test_vad_baseline.py SystemCode/tests/test_public_contracts.py -q
```

At this handoff, 100 offline tests passed. CI uses original PCM fixtures and synthetic weights, without downloading real weights. Real-weight export, interval equality on four development meetings and the CLI were checked locally; evidence remains in ignored Dataset. The existing macOS audio HTTP worker issue was outside this change, so these checks did not constitute full end-to-end validation.

## Shared candidate weights

The user authorized sharing the best TCN and CNN+GRU weights, network definitions, CPU/CUDA loading and standalone inference entries; see [candidate instructions](candidates/README.md). Members can use them for inference or further training. They did not replace the production CNN adapter above at this handoff.

## Downstream fragmentation update on 2026-10-26

Optional median filtering, short-segment removal and short-gap filling now have separate versions, with public TCN interval export. See [postprocessing and B's comparison entry point](POSTPROCESSING.md). The original default is unchanged. Development frame metrics do not establish DER improvement.

## TCN service wrapper added on 2026-10-27

A can explicitly select the service below. The Tiny CNN entry point and top-level lock fields remain. The `tcn` entry in `model.lock.json` fixes epoch 6, threshold 0.075, original weights and source SHA256, plus internal `min_speech_sec=0.5` filtering. It removes intervals strictly shorter than 0.5 seconds, with no median filtering or gap filling.

Install the backend dependencies and `requirements-tcn.txt` first (PyTorch 2.10.0; the official CPU wheel is suitable for CPU use):

```python
# Add SystemCode/models/vad and SystemCode/backend to the application import path.
from meettrace_vad.tcn_runtime import build_service

vad = build_service()  # Uses the bundled candidates/tcn.npz on CPU by default.
# Alternatively, build_service(model_path, device='cpu') accepts weights with the same SHA256.
speech = vad(recording, context)  # Recording, Context -> public SpeechIntervals
# Register versions.vad = vad.version when assembling Services.
assert vad.version == 'vad-tcn-e6-88f1e1f91e5f-pp-18a250677939'
```

Output uses half-open intervals in seconds on the original recording timeline, preserving meeting_id and duration. Callers need not remove short segments again; B's identical 0.5-second filter is idempotent. Additional smoothing requires a different version. Build once and reuse for inference. The service imports no experimental scripts, reads no labels, downloads no models and does not register itself with HTTP.

Input validation reuses the CNN checks: Recording, audio SHA256, 16 kHz mono PCM16, sample count/duration, complete reads and the one-hour limit. Inference uses 4096-frame blocks with a 31-frame halo, matching the candidate CLI boundary policy. It does not add the CNN digital-zero rule. Short-segment filtering runs over the full timeline rather than separately at block boundaries. Missing weights, incorrect checksums, invalid array names/shapes/dtypes/finite values or normalization fail explicitly without fallback.

Context checks cover hashing, audio blocks, before/after model calls and before/after postprocessing. Individual PyTorch/NumPy operations cannot be forcibly interrupted. CUDA can be selected explicitly but C had not verified it on a GPU; A validates deployment resources. The default CPU service does not change global thread counts. Tiny CNN does not require PyTorch; that dependency loads only when constructing TCN.
