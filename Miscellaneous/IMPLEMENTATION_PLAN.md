# MeetTrace implementation plan

## Current release and remaining acceptance (2026-10-28)

A published the [pinned public Hugging Face inference bundle](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium), default path `Dataset/bundles/medium-hf-v1`, with commit, manifest byte count and SHA pinned by `SystemCode/config/inference-release.json`. Anonymous complete cold download, asset verification, offline reuse of valid caches and short-audio GPU ASR/CTC passed; see the [inference guide](../SystemCode/models/inference/README.md) for acquisition rules. Large model files, experiment code and credentials do not enter GitHub.

2026-10-28 delivery status: explicit `--model-services` connects real TCN VAD, frozen medium/v5 whole-audio ASR/global CTC and B speaker/word-level merging; separate `--summary-services` connects real summaries and retries. OpenAI `gpt-6-luna` / reasoning `none` passed functional checks on several short samples. Ordinary startup still only prepares audio and stops at queued/vad. Full-meeting summary semantics, broad quantitative quality evaluation and cross-environment handover still await acceptance; the local turn/segment candidate is outside this release.

A coordinates clean-clone and full-workflow acceptance on target devices; B owns speakers/interface/user guide and C owns VAD/summaries. B/C asset handover and final evaluation of the three members' frozen system remain outstanding. Do not write the final report at this stage. Older dated records below describe historical limits only.

The staged acceptance records retain their original boundaries; B/C standalone modules are now delivered. A's unpublished local turn/segment candidate has only limited component validation; its real chain and HTTP integration await acceptance. See [processing routes, invocation prerequisites and validation boundaries](A_PROCESSING_ROUTES.md).

The starting point is the 2026-10-14 repository/CI foundation. Responsibilities remain A Whisper, B ECAPA-TDNN, C VAD. Completion criteria matter more than dates; first resolve unfrozen data/interfaces.

| Stage | Goal | A | B | C | Completion criteria |
| --- | --- | --- | --- | --- | --- |
| Foundation | Directories, materials, GitHub and CI | Coordinate shared configuration | Check speaker directory | Check VAD/frontend directories | Local checks, remote CI, PR automatic merging and main checks work |
| M0 | Data, interfaces and examples | Freeze splits, channels, label reading and shared objects | Speaker samples/result conventions | VAD labels, speech intervals and page examples | All three independently develop against the same examples |
| M1 | Baselines/model development | Pretrained ASR, alignment, backend; begin fine-tuning | Pretrained encoder, clustering; begin fine-tuning | Energy VAD baseline, neural training; mock interface | Each member has model training/inference entries and actual tests |
| M2 | Full workflow | Orchestration, storage and ASR | Speaker analysis/transcript merging | VAD, summaries, playback/export | Complete demonstration from upload through summary-source playback |
| M3 | Frozen system/experiments | WER, alignment and timing | DER, count and attribution | VAD F1, summaries/interface | Frozen model configuration, fair comparisons and failure cases |
| M4 | Final delivery | Overall report, startup guide and team package | Technical/experimental sections, user guide | VAD section and screen recording | Reproducible clean environment; report and demonstration agree |

Aim to finish delivery checks before 30 October and submit on 31 October according to course requirements. Run training, data downloads and paid APIs only when explicitly authorized for the relevant task; ordinary PR CI uses small examples.

## A stage 1 acceptance record (2026-10-14)

Initial shared configuration/interfaces completed: input boundaries, original-recording timeline, result/contract versions, strict public DTOs, HTTP requests/responses/error semantics, mock examples and offline tests. See the [public contract](API_CONTRACT.md). This is the interface part of M0; AMI splits/channels remain unfrozen. It does not establish completion of M0 overall, backend entry points or model functions.

Local acceptance ran public pytest, 47 CI infrastructure tests and repository checks; remote CI/merge results follow the current PR record. No model/audio downloads, training or paid summary calls ran. Next implement backend entry points only under explicit tasks, without treating contracts as running APIs.

## Shared priority steps and stage 2 acceptance (2026-10-14)

“Stage 2” here is the backend foundation in shared implementation priority, not allocation task A2 data splitting. The first five agreed steps are: 1 shared configuration/interfaces; 2 backend foundation; 3 SQLite/file storage; 4 upload/business queries; 5 audio decoding/normalization. Other models, alignment, VAD, merging, summaries, frontend and integration proceed under later explicit tasks; stage numbers do not authorize extra implementation.

Stage 2 completed a single FastAPI factory/local startup entry, shared configuration startup validation, real health/docs/OpenAPI, unified safe errors, request IDs and basic logging. Health is independently 1.1.0; existing configuration/result DTOs remain compatible at 1.0.0. All 83 existing public contract tests remain; new tests include real uvicorn startup across working directories→health→shutdown, plus error/log/configuration boundaries. Remote CI/merge evidence follows the current PR record.

This stage did not create SQLite/upload directories, meeting business routes or mock inference workflows; it did not download AMI/weights, train or call paid APIs. Stages 3/4 and complete M0/M1 remain unfinished. See [startup and verification](../SystemCode/backend/README.md).

## Stage 3 acceptance (2026-10-14)

Implemented ordered transactional SQLite migrations/lifecycle, internal meeting Repository, server-named bounded immutable FileStore, result history/current pointers and status CAS transactions. Database health actually checks schema/FKs; public DTO/config 1.0.0 and health 1.1.0 shapes remain unchanged. Files/DB are not claimed fully atomic; see backend README for recovery/limits.

Local verification includes existing contract/backend/storage/concurrency tests, real uvicorn startup across working directories/health/shutdown, actual sanitized startup failure with bad schemas, 47 CI infrastructure tests, repository/dependency/diff checks. Remote CI/merge evidence follows this PR. Stage 4 HTTP upload/query and stage 5 decoding have not started; no data/audio/weights downloaded, training performed or summary APIs called.

## Stage 4 acceptance (2026-10-14)

Upload/list/detail/status/transcript/summary and conditional original-audio HTTP connect to SQLite/FileStore, with bounded multipart receipt, atomic SQL registration, snapshot queries, public domain errors and single Range support. All 19 existing schemas/config/examples remain unchanged. A real local service upload→status/list→shutdown→restart with same DB/query smoke test passed; boundary/failure/log/FD-close/infrastructure checks follow this PR acceptance.

Upload 202 remains queued without a decoding worker. Stage 5 decoding, models/pipeline/LLM and summary retry/export remain unimplemented. Ordinary tests use only temporary synthetic bytes, without audio/data/model downloads. Remote CI/merge evidence follows the current PR.

## Stage 5 acceptance (2026-10-14)

Implemented real container/frame validation, 16k mono PCM16 normalization and original timeline/crop offsets. PyAV18.1.0 and NumPy2.3.4 wheels are pinned, without system FFmpeg CLI dependency. A dedicated audio runner handles post-202 preparation, concurrent token fencing, shutdown and old queued recovery. Success stops at queued/vad; failures store audio errors, without a model pipeline. health.audio honestly reports ready/not_ready; processing_ready=false. Internal schema v2 migration; 19 public schemas/config/examples unchanged.

Local acceptance covers freshly encoded/decoded examples in four formats, mono/stereo/silence/impulses, AAC tail padding/edit rejection, sample quantization mapping, truncation/boundaries/subprocess cleanup, mutual exclusion across two DB connections, v1 history migration/rollback, real default CLI upload→prepare→restart without duplicate artifacts, existing HTTP/storage/contracts and 47 infrastructure tests. Backend README documents compatibility/failure/recovery limits; remote CI/merge follows this PR. No AMI/media/weights downloads, training, LLM calls or VAD/ASR/speaker/full orchestration implementation.

## A stage 6 acceptance (2026-10-14)

Frozen AMI scenario-only development subset and single Array1-01 distant channel: train ES2002/ES2005, dev ES2011, test ES2004, all 16 meetings. Downloaded official real sources, froze hashes, completely decoded and read/verified shared labels: 949237016 raw audio bytes, 29663.4749375 seconds (about 8.24 h), 81233 lexical words/7564 segments, zero overlapping physical participants across splits. Durations use PCM frames, not nominal metadata duration. Shared references and audio-only inference indices are clearly separate; B/C readers and inherited crop splits are usable, with 19 public schema shapes unchanged.

Bounded HTTPS downloads/immutable caches, selected-only safe ZIP reading, NXT namespace/href/ID/per-meeting physicalID, original-second timelines and source provenance are reviewable. Thirteen malformed upstream nonlexical events and one malformed nonlexical-only segment preserve raw values and are explicitly excluded, without invented times. VAD/speaker references use lexical-containing transcriber segments; word times are upstream forced alignments, not precise manual speech boundaries. See the [data guide](../SystemCode/data/README.md) for definitions, commands, real statistics and anomalies.

Offline tests create original tiny XML/PCM examples, with no CI network or AMI/model downloads. Local acceptance covers real 16-meeting prepare→reuse→validate, public contracts/HTTP/storage/audio/shared-data and 47 infrastructure regressions. Remote CI/merge follows this PR. No model-specific crops, training, forced alignment, inference, summary APIs or full pipeline ran; the development subset is not a full AMI benchmark or model result.

## A stage 7 acceptance scope (2026-10-15)

Added strict internal contracts for six A/B/C services, explicit synchronous orchestration, stage states/safe structured events, complete model versions/checkpoints, token/PID creation identity and dual-revision CAS. VAD→ASR→alignment→speaker→transcript→summary uses predicted inputs without reading AMI references/true speaker counts. WordTimeline/transcript bundles publish in one transaction; summary failures preserve transcripts, and separate retry does not rerun earlier stages. Ordered schema3 migration preserves v1/v2 data/history; behavioral regressions cover failed rollback, old-owner/old-summary fencing and version updates.

Explicit CLI creates a new original synthetic WAV, genuinely decodes it, then runs mock-* services using separate default Dataset/demo DB/storage. Demo provenance registers transactionally with meeting/original; AudioRecord.is_demo is immutable after first save. success/silence/processing-failure/summary-failure are queryable through the same existing backend; silence calls no downstream models or summaries. Ordinary HTTP uploads remain is_demo=false and stop at queued/vad, with health.processing_ready=false and real models not_implemented. Internal/CLI summary retry is implemented; HTTP summary retry is registered (409 without a summary service; `--demo-services` explicitly connects mocks). HTTP JSON/TXT export is implemented, rendering immutable history by version.

Tests include real cross-working-directory CLI→existing run.py→HTTP/Range→shutdown→retry→restart/query. No models/weights/Whisper baseline/WER/real alignment or merging algorithms/LLM/frontend/export/data downloads/training ran. Synchronous adapters use cooperative 120-second deadlines and cannot forcibly terminate arbitrary Python callbacks. See the [orchestration guide](../SystemCode/backend/meettrace_backend/pipeline/README.md) for recovery/integration limits. Local/remote CI/merge evidence follows this PR and delivery records.

## A stage 8 scope (2026-10-15)

Standalone pretrained Whisper small acquisition/verification, audio-only long-recording inference, complete four-meeting dev corpus WER and Recognition adapter. Configuration/model revision/hashes are frozen; raw predictions/references stay in ignored Dataset, with test reserved for final comparison. No fine-tuning, forced alignment, real VAD/speaker/merging/LLM/frontend/export or HTTP model lifecycle integration. See SystemCode/models/asr/README.md and experiment records for reproduction/measurements.

## Local research and project integration

Accuracy tuning, model/alignment comparisons, dedicated tests and records stay local without per-round GitHub submissions. Deliver inference/integration code and regression tests actually needed for selected methods through normal PR/CI. See the [inference guide](../SystemCode/models/inference/README.md) for standalone bundles/interfaces. Do not write the final report at this stage; summarize the full adjustment process after integration.
