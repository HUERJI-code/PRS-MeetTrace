# Released Whisper medium inference

This module assembles the released whole-audio ASR + Robust global CTC, with standalone CLI and shared `AsrService`/`AlignmentService` adapters. Explicit HTTP model mode adds real TCN VAD and B's ECAPA speaker/transcript merging; real summaries use a separate switch. Ordinary backend startup stops at `queued/vad`. See the [backend guide](../../backend/README.md).

## Frozen identity and bundle

Current ASR is `whisper-medium-ft-v5-a594e9c8ec1cb87a8032230331773901`: OpenAI Whisper medium revision `abdf7c39ab9d0397620ccaea8974cc764cd0953e`, full fine-tuning update 252, weight SHA-256 `e0596a7b6a1f4271eb4faf40032faf31e5e80407a3ed39a1986096176352b6e4`. It uses 30-second outer windows, English/transcribe, FP16/eager and frozen reference-independent bounded v5 decoding controls. If all complete controlled candidates fail, retain the primary unchanged and mark unresolved. Join text with literal spaces without word deletion/deduplication; coarse segments are not word times.

Alignment uses Robust-Libri revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`, weight SHA-256 `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`, F32 CUDA/eager and the official all-one mask. Global CTC policies and posterior/duration/blank thresholds are frozen. Alignment identity derives from bundle, policy and execution source.

Default path `Dataset/bundles/medium-hf-v1` comes from `meettrace_inference/default.profile.json`. [inference-release.json](../../config/inference-release.json) pins:

- Public repository: [Mizhiwu306/prs-meettrace-whisper-medium](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium).
- Revision: `d287824cdc743418f36a47d96e4025202950f644`.
- Manifest: 26383 bytes, SHA-256 `dcd108a7febd018c307b4939a590f3214b0609ebd72caa37bb74719c43e59bec`.

Existing valid bundles take offline priority. Only if the target directory is absent do explicit HTTP model preparation, `Assembly(...)` or CLI `infer` acquire approximately 4.3 GB: 20 allowlisted assets plus `bundle.json`. Each byte count/SHA is verified before atomic publication under an acquisition lock. No login/token is needed. Invalid/incomplete existing directories fail without replacement; ordinary startup/health and `validate`/`preflight` never download. Fix setup failures and restart the backend.

The bundle contains selected model/config/processor/tokenizer files, licenses and modification notice; no audio, references, optimizer or training caches. Validation rejects extra files, links, traversal and incompatible execution-source fingerprints. CPU preflight scans all 1361 locked tensors for finite values. Actual runtime separately requires strict loading and matching tokenizer/configuration. `export` is publisher-only packaging from original selected assets, not a fresh-install step. Older local bundles are not part of the delivery guarantee.

## Install and run

Python 3.11 is the project baseline; Python 3.12 was used for local model checks. Install official torch/torchaudio 2.10.0 CUDA 12.8 wheels, then `SystemCode/backend/requirements-models.txt` as described in the backend guide. Metadata-only tooling uses `requirements-metadata.txt` without Torch/Transformers. Full inference supports CUDA:0 only; unavailable CUDA, device/dependency mismatches or incomplete loading fail without CPU fallback.

Prepare [B speaker assets](../speaker/README.md#models-and-acquisition) separately; C's TCN asset ships with the clone. Start real HTTP transcription, allowing missing A-bundle acquisition:

```powershell
python SystemCode/backend/run.py --model-services
```

Standalone validation and inference from repository root:

```powershell
python SystemCode/models/inference/run.py validate --bundle Dataset/bundles/medium-hf-v1
python SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
python SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-hf-v1 --audio Dataset/raw/audio/ES2002a.Array1-01.sample.wav --meeting-id sample-001 --output Dataset/runs/inference/sample-001 --deadline 1800
```

Omitting `--bundle` selects the same default. `infer` accepts compliant 16 kHz mono PCM16 WAV; alternatively use internal Recording JSON through `--recording` instead of `--audio/--meeting-id`. Relative paths anchor to repository root and reject traversal/links; absolute bundle/audio/recording paths are supported. Output must be a new Dataset directory and cannot overwrite existing runs. Identical execution code works without `.git`; Git metadata is optional provenance. Source changes during a run prevent successful publication.

Outputs include Recognition, WordTimeline, primary/raw trace, v5 selections/chunks and character/failure diagnostics. `--save-emissions` additionally saves private log probabilities/centers. Successful `run-summary.json` publishes last with file hashes, versions, device/loading configuration and allocated/reserved GPU memory. Cancellation/budget excess publishes no success.

## Resource and concurrency limits

Standalone CLI deadline defaults to 1800 seconds, maximum 21600; callable adapters retain or shorten caller Context. The synchronous Pipeline default is 120 seconds; HTTP uses a parent hard timeout. Inputs are limited to 3600 seconds/200 MiB, Recognition to 50000 words/2000000 text characters, single JSON to 64 MiB and total output to 256 MiB.

Global CTC retains 100000-state, 8e9 frame-state-cell and 256 MiB estimated-DP limits. A legal one-hour input can exceed these budgets and fail without truncation/windowing. Observed peak GPU allocated memory above 26 GiB also fails. These checks do not reserve hardware memory or guarantee completion within the deadline.

Whisper loads, runs and releases before Robust loads. `Assembly.infer` holds one CUDA:0 deployment lease; individual adapter calls hold their own. Contention returns busy. Default locks are `Dataset/runtime/inference-gpu-leases`; across deployments use the same absolute `MEETTRACE_GPU_LEASE_DIRECTORY` or CLI `--lease-dir`. This coordinates cooperating callers only. Stale/unknown locks are never automatically stolen; verify owner exit across deployments before targeted cleanup.

Models set process-wide seed 0, determinism, TF32-off and fixed CUBLAS settings; same-process integrations must accept them. No cross-GPU numerical identity is guaranteed. Cooperative checks cannot immediately interrupt individual CUDA kernels, hashes or model loading; HTTP hard termination is provided by its worker parent.

## B/C interfaces and interpretation

`Assembly(bundle, context).asr` and `.alignment` provide `WhisperAsrService`/`CtcAlignmentService`; copy their `.version` values into corresponding `Services.versions` fields. Supply real VAD/speaker/transcript/summary owner implementations or explicitly marked demos through the [pipeline interfaces](../../backend/meettrace_backend/pipeline/README.md).

The standalone CLI does not run VAD. Its unused empty `SpeechIntervals` placeholder is not a no-speech prediction and must never be used as Pipeline VAD output. ASR/alignment preserve original seconds, word IDs/text/order, ASR version and transcript revision. Failed alignment keeps both times null; do not interpolate or zero-fill. `aligned` only means acoustic thresholds passed, not correct text/timing or calibrated confidence. B merging and C/UI/export integrations must preserve unknown speakers, `needs_review` and missing playback anchors.

Synthetic interface examples: [Recognition](examples/recognition.synthetic.json), [WordTimeline](examples/words.synthetic.json), [notes](examples/README.synthetic.json). They illustrate the interfaces; measured performance and evaluation protocols are in the [final report](../../../ProjectReport/PRS-Group7-MeetTrace-Final-Report.docx).
