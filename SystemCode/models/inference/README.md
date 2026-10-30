# Default fine-tuned Whisper medium inference handover

This page describes the released default whole-audio ASR + Robust global CTC. A's unpublished local turn/segment candidate shares medium/v5, but does not call Robust or generate WordTimeline by default. See [processing routes, invocation prerequisites and validation boundaries](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

This module assembles selected Whisper and fixed Robust global CTC, providing bundles, CPU preflight, a general CLI and ASR/AlignmentService. Standalone CLI/Assembly defaults to the medium profile. Explicit HTTP model mode reuses these adapters through backend processing, connecting real TCN VAD and B speaker/word-level merging. Ordinary startup still only prepares audio; summaries are unconfigured. Limited real GPU/HTTP functional acceptance passed on this machine; model quality benchmarks and full-meeting summary quality acceptance run separately. See the [backend guide](../../backend/README.md).

## Candidates and uncertainty

Current ASR: `whisper-medium-ft-v5-a594e9c8ec1cb87a8032230331773901`, based on OpenAI Whisper medium revision `abdf7c39ab9d0397620ccaea8974cc764cd0953e`, locally full-fine-tuned update 252, weight SHA `e0596a7b6a1f4271eb4faf40032faf31e5e80407a3ed39a1986096176352b6e4`. 30-second outer windows, English/transcribe, FP16/eager; frozen v5 reference-independent bounded decoding controls trigger fixed prefix/tree controls from original execution evidence/output anomaly classification. If all complete candidates fail, preserve primary unchanged and mark unresolved. Join with literal spaces, without deduplication/deleting words. Coarse segments are not word times. Alignment fixes Robust-Libri revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`, weight SHA `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`, F32 CUDA/eager/official all-one mask, reusing original global CTC and every posterior/duration/blank threshold. Independent alignment version derives from bundle, policy and execution source, without impersonating old experiment versions.

`aligned` means only acoustic thresholds passed, not accuracy, calibrated confidence or known speakers; large timing offsets remain possible. failed always has both times null; B/C should preserve unknown times/playback review prompts. Accuracy experiments, parameter comparisons and per-run results stay local, with final report synthesis after integration.

## Standalone bundles

Export into a new ignored `Dataset/bundles/...`: 20 fixed assets, then `bundle.json` published last. ASR includes selected model/config/generation_config and eight processor/tokenizer files from the original base; alignment retains seven official files including the model card; root contains Apache-2.0 text and attribution/modification NOTICE. The manifest includes complete byte/SHA lists, model versions/weight_identity, policies, execution-source compatibility fingerprints and export provenance. Names/shapes/dtypes of 947+424 safetensors tensors are locked; CPU preflight scans every tensor for finite values using NumPy/tokenizers, without importing Torch/Transformers/CUDA.

Only explicit export reads selected training identity/binding/plan and selection pointers to prove selection identity. After export, validate/preflight/load/infer need only bundle/code. Bundles exclude optimizer, RNG, training caches, audio, references, existing predictions, AMI indices and old emissions. Full weight_identity includes only configuration/training binding and selection-document hash metadata/hashes, without label text or absolute machine paths. Normal inference neither imports experiments nor reads old run/dev results. Acquisition is limited to explicit entries/pinned sources below, without changing models/fallback.

Validate asset lists, manifest structure, exact directory sets and safe paths; reject links, traversal, extra files/empty directories and invalid hashes. Existing bundles/runs cannot be overwritten. Cancelled copies leave incomplete directories/failure records without successful manifests. CPU preflight does not claim GPU strict loading; actual runtime checks all four loading lists empty, model configuration and real tokenizer English/transcribe prefix encoding.

## Pinned Hugging Face release and first acquisition

New default path: `Dataset/bundles/medium-hf-v1`; old `medium-http-v1` remains with its manifest unchanged. `SystemCode/config/inference-release.json` pins public `repo_id`, 40-character commit revision, manifest bytes and SHA-256. Deployment follows those actual pins, without floating main/tags, Hugging Face login or tokens. Missing valid pins fail explicitly.

A's bundle is published in the [public Hugging Face repository](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium), pinned revision `d287824cdc743418f36a47d96e4025202950f644` ([pinned tree](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium/tree/d287824cdc743418f36a47d96e4025202950f644)). Upload and anonymous remote verification of 22 files completed (21 bundle files plus separate model card). Manifest: 26383 bytes, SHA-256 `dcd108a7febd018c307b4939a590f3214b0609ebd72caa37bb74719c43e59bec`. Anonymous cold download was verified: all 21 bundle files acquired and all 20 asset hashes matched the source. With download transport/release reads disabled, the valid local bundle was reused, verifying offline priority. Short-audio real GPU ASR+CTC also passed with unchanged model/policy hashes. These are limited functional checks, not accuracy improvements. Use code containing automatic acquisition and matching release configuration, then restart the backend.

Existing complete valid local bundles run offline first. Only when the target directory is absent do explicit HTTP model background preparation, `Assembly(...)` construction and CLI `infer` acquire the full A inference bundle: 20 assets plus `bundle.json`, including fine-tuned Whisper medium, fixed Robust-Libri, processors/tokenizers/licenses. First acquisition is about 4.3 GB, requiring network, disk and initial preparation time. Only fixed allowlisted assets are accepted, each byte count/SHA verified, followed by complete bundle validation and atomic publication. An exclusive lock protects concurrent acquisition at the same path. Existing invalid/incomplete bundles fail without silent overwrite/repair; operators handle stale locks only after verifying the original process ended.

Ordinary backend startup/health requests do not download. Explicit model preparation reports health not_ready; after preparation, remaining dependencies/models must still pass checks. Fix failures and restart. `validate`/`preflight` check only existing bundles; first deployments may start explicit model mode, wait for preparation, then run these offline checks. Restart the backend for new code to take effect. B/C TCN/speaker assets retain existing delivery methods and are outside A's public bundle; it contains no meeting audio, transcripts or training state.

## Environment and operation

Python3.11+; verified environment: Python3.12, torch2.10.0+cu128, transformers4.57.6, safetensors0.7.0, numpy2.3.4, tokenizers0.22.2, huggingface-hub0.36.2. Ordinary CI uses Python3.11, installing backend and `requirements-metadata.txt` only, without Torch/Transformers. Full HTTP model environments follow [backend installation](../../backend/README.md): install torch/torchaudio 2.10.0 from the official cu128 index, then `SystemCode/backend/requirements-models.txt`. That aggregate includes backend/inference/speaker/TCN dependencies, without using the CUDA index for other PyPI packages. Historical ASR dependency files remain unchanged; metadata dependencies here pin actually installed versions. Hub hf-xet transport dependencies on Linux/other architectures are separately pinned and unused offline.

Full model inference supports CUDA:0 only. CPU performs validation/metadata and deterministic empty paths without acoustic frames, without CPU model fallback. Dependency/device mismatches, unavailable CUDA or incomplete strict loading fail. Models set process-wide seed0/determinism/TF32off/fixed CUBLAS settings; future same-process models must explicitly accept these settings. No cross-GPU numerical identity guarantee.

```powershell
.venv/Scripts/python.exe SystemCode/backend/run.py --model-services
```

New users first prepare [B speaker assets](../speaker/README.md) (private GitHub Release requires repository access, plus a pinned public HF snapshot); C TCN assets ship with the repository. Explicit startup above automatically acquires a missing A bundle. After health reports ready, stop the service for offline checks if desired. `export` is publisher-only offline packaging requiring original selected assets, not the first fresh-install step:

```powershell
.venv/Scripts/python.exe SystemCode/models/inference/run.py validate --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-hf-v1 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001 --deadline 1800 --save-emissions
```

`infer` also accepts internal Recording JSON through `--recording` instead of `--audio/--meeting-id`; any compliant 16k mono PCM16 WAV is accepted, without a fixed meeting list. Bundle/audio/recording may use absolute paths. CLI relative paths anchor to repository root, rejecting `..`/links. Output must be a new Dataset directory. Copying bundles elsewhere or distributing identical code without `.git` remains valid: production compatibility uses execution source/policy, not export HEAD, clean worktrees or old experiment freezes. Optional Git information is provenance only, null without Git. Unrelated document edits do not block execution; execution-source changes during a run prevent successful return/publication.

Outputs include Recognition, WordTimeline, primary/raw trace/v5 control selection/chunks and character/failure diagnostics. `--save-emissions` additionally saves private log_probs/centers for independent recomputation. Successful `run-summary.json` publishes atomically last, including all file hashes, versions, device/strict loading/effective configuration, peak and post-release allocated/reserved memory. Actual indented/LF JSON, summary/source maps and npz headers count toward byte budgets; excess/cancellation publishes no success.

## Resources and concurrency

Default standalone CLI cooperative deadline: 1800 seconds, explicitly reducible, maximum 21600 seconds. Callable adapters retain or shorten caller Context. Synchronous Pipeline still defaults to 120 seconds; explicit HTTP model mode applies a hard parent-process timeout to configured worker deadlines. See backend guide.

Inputs: at most3600 seconds/200 MiB. Recognition: at most50000 words/2000000 text characters. Single JSON64 MiB, total output256 MiB. After ASR prediction and before Robust loading, enforce original100000-state/8e9-frame-state-cell/256 MiB estimated DP budgets. Valid one-hour audio may still exceed DP limits and fail explicitly, without truncation/windowing to bypass them. Observed peak GPU allocated memory above 26 GiB also fails, without automatic precision/batch/threshold changes. This checks safety boundaries rather than guaranteeing hardware memory reservation.

Models run Whisper→release→Robust resident; independent adapter calls release models afterward. All of `Assembly.infer` holds one CUDA:0 deployment lease; separate asr/alignment calls hold one each. Reentrant/thread/process/different-bundle contention on the same directory returns busy without queuing. Default locks: Dataset/runtime/inference-gpu-leases. Across checkouts/deployments, use one absolute `MEETTRACE_GPU_LEASE_DIRECTORY` or `--lease-dir`. API/env custom directories must be absolute; CLI relative values anchor to repository root. This coordinates cooperating callers only, cannot block external CUDA programs and does not change driver exclusive mode. Hard-kill stale locks are not automatically stolen; first manually verify pid/owner ended and all deployments have no active users, then handle only that lock.

Loading/generation/CTC check cancellation/timeouts at safe boundaries. CUDA kernels, individual hashes and model loading are not hard-interruptible and may finish before responding. Exception boundaries clear original model/activation traceback frames and owned references, then raise fixed-class errors without original model frames. Record allocated/reserved distinctly; empty_cache does not remove CUDA contexts. CPU checks and later limited GPU parity acceptance for this medium-default switch are separately recorded, without reusing old small timing/memory numbers. Existing runtime evidence stays local; duration varies with input, with no guarantee every recording finishes within 1800 seconds.

## B/C handover

Callable entries are `.asr`/`.alignment` on `Assembly(bundle, context)`, implementing existing AsrService/AlignmentService signatures through WhisperAsrService/CtcAlignmentService. Set corresponding `Services.versions` fields from `.asr.version`/`.alignment.version`. Other VAD/speaker/transcript/summary services must be real owner implementations or explicit demos; do not fabricate services merely to fill Services.

```python
assembly = Assembly(context=context, lease_dir=shared_absolute_lease_dir)
services = Services(
    versions=Versions(vad=vad.version, asr=assembly.asr.version,
        alignment=assembly.alignment.version, speaker=speaker.version,
        transcript=transcript.version, summary=summary.version),
    vad=vad, asr=assembly.asr, alignment=assembly.alignment,
    speaker=speaker, transcript=transcript, summary=summary)
```

CLI does not run VAD. Internal empty `SpeechIntervals` is only an unused placeholder for existing whole-audio adapters, not an actual “no speech” prediction; never pass it into Pipeline as VAD output. ASR/alignment preserve original seconds, original word_id/text/order/model_version and transcript revision. Failed times are not zero-filled/interpolated or guessed from coarse segments. B speaker/merge preserves unknown/needs_review; C interface/export must show unknown times without fake playback anchors for failed words. Public contracts continue to constrain merged results.

Original manually synthesized interface examples: [Recognition](examples/recognition.synthetic.json), [WordTimeline](examples/words.synthetic.json) and [notes](examples/README.synthetic.json), covering ordinary candidates, unsupported text and supported text with unknown times; not model output/real recordings. For batch checks, call the same CLI on individually chosen inputs into separate new directories and verify each summary's success/versions/hashes/failed counts. Do not reuse existing directories or drive normal inference with dev indices/old predictions.

## HTTP integration and remaining acceptance

Explicit HTTP model mode provides persistent queues, terminable workers, owner/CAS recovery and health1.2.0 readiness semantics. Ordinary default startup remains queued/vad. Summary/LLM is outside this assembly; successful transcripts honestly retain partial_success/no-summary status. Integration changes no algorithms, model weights or frozen thresholds.

2026-10-28 limited real GPU/HTTP functional acceptance on this machine covered60-second speech, 2-second silence and complete ES2011a (1113.845375 seconds), plus cancellation, export/Range and checkpoint recovery after shutdown. Full-meeting Recognition/alignment words exactly matched frozen whole-audio controls. Recovery neither repeated ASR nor created a second transcript version; no worker/queue/GPU lease remained active. The new deployment bundle's20 assets/policies match the old bundle; CPU preflight checked1361 tensors for finite values. Detailed receipts stay local; these results do not establish quality benchmarks, LLM integration or cross-platform acceptance.

## Default profile and historical reproduction

`meettrace_inference/default.profile.json` stores default relative path `Dataset/bundles/medium-hf-v1`. CLI validate/preflight/infer without `--bundle` and `Assembly(context=context)` use it; explicit `--bundle` still passes current medium selection-lock validation. Invalid hashes, incompatible source identities or unavailable CUDA fail explicitly, never falling back to small.

Current release bundles are built through explicit export. CPU validate/preflight only validate existing bundles offline, without downloading or visiting original training directories; runtime requires only bundles and identical execution code. New provenance uses real medium training_identity, binding, plan and selection-pointer document hashes without inventing old run/checkpoint schemas. Original pointers remain historical facts at selection time and are not rewritten; default adoption has a separate local receipt.

Old small models/asr Config/LOCK/native/baseline, bundles and frozen results remain historical. Pre-change execution source/public configuration documents are archived in ignored `Dataset/local-research/medium-default-switch-v1/legacy-source`; `archive.json` records original paths, bytes and SHAs. Historical replay uses a separate checkout at commit `509390e`, overlaying corresponding source paths with this archive tree and using original Dataset bundles; never load old small bundles with current medium source. Accuracy experiments/selection evidence remain unpublished; do not write the final report at this stage.

Historical default bundle v2 migrated execution-source bytes only (EOF formatting/default bundle path); ASR weight identity/v5 control algorithm unchanged. v1 bundles, source snapshots and then-passed two-window GPU parity evidence stay local; v2 passed CPU validate/preflight at that time. These historical records remain separate from this HTTP functional acceptance.

The historical 2026-10-28 HTTP deployment bundle is `Dataset/bundles/medium-http-v1`, reexported offline with the same selected weights/processors/frozen policies as old medium-default-v2. Old bundles remain and cannot be overwritten. Execution-source changes such as health/service contracts require new source bindings, producing new bundle/alignment deployment identities; never edit old manifests or bypass compatibility. Prepare dependencies/local assets before this page's validate/preflight and explicit backend model mode. Old v2/parity records here are historical and do not establish this real HTTP/GPU acceptance.
