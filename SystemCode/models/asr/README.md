# Whisper ASR module

The small baseline on this page remains historical. The current default is medium/v5 whole-audio ASR/CTC, alongside A's local turn/segment candidate with unpublished code; neither is connected to the complete HTTP model lifecycle. See [processing routes, invocation prerequisites and validation boundaries](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

Independently acquires, verifies and runs openai/whisper-small offline (multilingual small, not small.en), measuring corpus WER on four frozen complete dev meetings. No fine-tuning, forced alignment or real VAD/speaker/merging/LLM/frontend/export implementation. Ordinary HTTP remains queued/vad, with health.processing_ready=false and model lifecycle status unchanged; this does not establish full-pipeline readiness.

## Installation and acquisition

Install backend requirements first, then optional ASR dependencies in the repository virtual environment. CI adds only RapidFuzz, without torch/transformers/models. All caches, weights and runtime text stay in ignored Dataset.

```powershell
.venv/Scripts/python.exe -m pip install -r SystemCode/models/asr/requirements-cuda.txt --cache-dir Dataset/cache/pip
.venv/Scripts/python.exe -m pip install -r SystemCode/models/asr/requirements-runtime.txt --cache-dir Dataset/cache/pip
.venv/Scripts/python.exe SystemCode/models/asr/run.py download
.venv/Scripts/python.exe SystemCode/models/asr/run.py validate
```

The [official PyTorch installation table](https://pytorch.org/get-started/previous-versions/) provides torch2.10.0 CUDA12.8 Windows/Linux wheels; [Blackwell documentation](https://pytorch.org/blog/pytorch-2-7/) confirms CUDA12.8 support. Actual sm_120 kernels passed on this machine. Transformers4.57.6 and safetensors0.7.0 are intentionally pinned, without claiming they are latest. [Whisper API](https://huggingface.co/docs/transformers/v4.57.3/en/model_doc/whisper). No global environment/CUDA Toolkit changes. CPU requires explicit device=cpu/dtype=float32 and same-version CPU torch; CPU was not tested here. CUDA failures do not automatically fall back.

model.lock.json pins revision973afd24965f72e36ca33b3055d56a652f456b4d and 11 files/971367937 bytes. Weight SHA256 comes from HF LFS; other SHA256 values are locally observed pinned HTTPS content. Follow the [official model Apache-2.0 license](https://huggingface.co/openai/whisper-small/tree/973afd24965f72e36ca33b3055d56a652f456b4d). AMI attribution/CC BY4.0 is in the shared data README. Safetensors only, without pickle/trust_remote_code. The model is about 1 GB, CUDA wheel 2.867 GB, with several additional GB for installation/cache.

Default: Dataset/checkpoints/asr/whisper-small/<revision>/. Only download uses the network, allowing HTTPS Hugging Face/hf.co download hosts, 30-second socket timeout and 1800-second per-file deadline. Download into random temporary files; after complete byte/hash checks, publish atomically using hard links. Existing files are fully verified before reuse. Interrupted files restart from zero; complete files need no network. Rerun partial failures. Ctrl+C/SIGTERM cancellation exits 130; an active network read may wait for timeout. Delete only this run's temporary files. Hard-kill .asr-download-* remnants are safely ignored and never loaded, without broad cleanup. Unknown files/directories, symlinks/junctions or mismatched existing content fail, without overwriting or changing revision. Offline validate/infer fails on missing files without remote fallback.

## Inference and evaluation

```powershell
.venv/Scripts/python.exe SystemCode/models/asr/run.py infer --config SystemCode/models/asr/baseline.config.json --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --output Dataset/runs/asr/chosen-audio-v1
.venv/Scripts/python.exe SystemCode/models/asr/run.py baseline --config SystemCode/models/asr/baseline.config.json --output Dataset/runs/asr/dev-baseline-v1
```

Absolute script paths work from any cwd; relative paths anchor to the repository. Audio/output stay within Dataset, without .. or links; output must be new and cannot overwrite evidence. Configuration strictly rejects unknown fields and other revisions/models/prompts/sampling settings. Frozen English/transcribe, greedy/beam1, temperature0, max_new_tokens440, seed0, float16 CUDA0, eager attention, deterministic algorithms, TF32 disabled and CUBLAS_WORKSPACE_CONFIG=:4096:8. No cross-device token-by-token equality guarantee.

Input is complete 16k mono PCM16 audio only, with contiguous non-overlapping 30-second windows [0, 480000),[480000, 960000),…; the processor zero-pads the final shorter window. Independent windows have no preceding prompt, oracle VAD, reference crops, count or identity hints. Join windows with spaces, retaining repeated boundary text; windows can split words/lose context and silence can hallucinate. Input start/end_sample are not word/sentence times. return_dict_in_generate=True preserves raw prefix/EOS, recording token sequence length, EOS and possible_token_cap (not ending in EOS) for audit without hiding truncation.

Baseline runs all 6293.504125 seconds of ES2011a/b/c/d through the shared audio-only index, reading references for scoring only after all predictions are saved. ES2004 test is neither inferred nor scored here, remaining for final frozen comparison; existing 16-meeting data is not changed/redownloaded.

Scoring uses the project's frozen english-ascii-v1: NFKD, remove combining diacritics, casefold, normalize curly apostrophes, remove internal ASCII apostrophes, replace other non-a-z/0-9 characters with spaces and split. No number/abbreviation expansion or filler removal; reference/hypothesis receive identical treatment. Sort all lexical events by (original start_sec, agent ASCII, source word event index) into one stream, rather than concatenating whole speakers. Serial overlap ordering affects WER; the single distant channel, fixed windows and normalizer make this an unofficial AMI benchmark. Future comparisons must preserve these definitions. RapidFuzz3.14.3 Levenshtein.editops computes minimum edit paths (S/D/I ties follow its fixed implementation). Corpus WER=sum(S+D+I)/sum(reference words), not mean meeting WER. Empty-reference WER=null with insertions retained; an overall zero denominator is also null.

Ignored per-meeting prediction/scoring JSON contains complete text/windows. Summaries include audio/reference/prediction/config/model-lock/manifest/normalizer hashes, SHA/dirty state, commands, dependencies/device/dtype, counts/timings. One one-second synthetic silence warmup and loading are timed separately. Meeting time includes WAV checks/hashes, features/generation/final hashes, with GPU synchronization, excluding load/warmup/scoring. Failures save only failure records; completed predictions remain, unfinished runs do not automatically resume inference, and no summary publishes. Per-run results/accuracy research records remain local.

## Stage 7 adapter and offline tests

WhisperAsrService(runtime) implements AsrService: Recording/predicted SpeechIntervals/Context -> Recognition, explicitly using complete audio and ignoring speech crops. Stable word_id/text/model_version only, without fake times. Original duration remains, allowing normalization quantization <=0.5 sample; extremely short sources retain one standard sample under PreparedAudio's min-one-sample rule. Callers set Services.versions.asr to adapter.version. Check context per window/per generation-token iteration and before returning; load/features/kernels are not forcibly terminable workers. Baseline has an independent six-hour deadline; pipeline uses its supplied 120-second cooperative deadline, without late publication. Real other-service/lifecycle integration remains future work.

test_whisper_baseline.py uses original PCM/stubs to cover configuration, hash/download errors/cancellation/recovery/collisions, normalizer/S/D/I/corpus, reference ordering, window concatenation, adapter quantization/no word times and cancellation without late publication. CI does not access models/AMI.

Runtime sets process-wide torch seeds, deterministic algorithms, TF32 and CUBLAS_WORKSPACE_CONFIG; other same-process model users must assess these fixed global settings.

## Native and selected-model entries

`NativeRuntime`/`NativeWhisperAsrService` provide explicit timestamp/in-window seek protocols with independent versions; coarse segments are not word times. `run_native_baseline.py` is a development evaluation entry, saving results in local Dataset. Default `run.py` configuration/service identity remains independent.

Selected fine-tuned weights and Robust-Libri alignment assemble through the [standalone inference module](../inference/README.md), using complete bundles for offline inference/service handover. Accuracy experiments/per-run reports stay local, with final report synthesis after integration.

## Historical entries

This directory's small Config, LOCK, native, training and baseline CLIs are frozen historical reproduction entries. Since 2026-10-25, future project default ASR is fine-tuned medium full/update 252 + v5, using `../inference/` independent configuration, default profile and bundle, without implicit switching through this CLI.
