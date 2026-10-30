# MeetTrace project scope

2026-10-28 delivery status: explicit `--model-services` connects real TCN VAD, frozen medium/v5 whole-audio ASR/global CTC and B speaker/word-level merging; separate `--summary-services` connects real summaries and retries. OpenAI `gpt-6-luna` / reasoning `none` passed functional checks on several short samples. Ordinary startup still only prepares audio and stops at queued/vad. Full-meeting summary semantics, broad quantitative quality evaluation and cross-environment handover still await acceptance; the local turn/segment candidate is outside this release.

Descriptions below with older dates or numbered stages record implementation limits at that time. Current behavior follows this section, the [backend guide](../SystemCode/backend/README.md) and [inference guide](../SystemCode/models/inference/README.md).

Summary integration supplement: separate `--summary-services` connects C's real source-validation service, summary workers and the full/retry call gate; disabled by default, it supports HTTP summary-only mode for existing transcripts. Configuration readiness represents local conditions only, with no startup network probe. The user selected OpenAI `gpt-6-luna`/reasoning `none` for initial short-sample validation; limited real requests were verified. This does not establish full-meeting summary quality. Keys exist only in the server environment; see the [summary guide](../SystemCode/backend/meettrace_backend/summary/README.md) for budgets and boundaries.

2026-10-28 status: explicit HTTP model mode connects frozen medium/v5 whole-audio ASR + global CTC, real TCN VAD and B speaker/word-level merging, with persistent queuing, process timeouts/cancellation and recovery. Ordinary startup remains queued/vad. Without configured summaries, transcripts can be queried/exported and status is partial_success; health 1.2.0 reports transcription and summary readiness separately. Limited real GPU/HTTP functional acceptance on this machine covered one full meeting, short speech, silence, cancellation and restart recovery; model quality benchmarks, full-meeting summaries and cross-platform acceptance remain outstanding. A's turn/segment is an unreleased local candidate and is disabled here. See the [backend guide](../SystemCode/backend/README.md) and [processing route boundaries](A_PROCESSING_ROUTES.md). Older pending-integration statements below are retained as history.

**2026-10-25 current default decision:** future project ASR uses fine-tuned Whisper medium full/update 252 with frozen v5 bounded decoding controls; see the inference README for the standalone public entry and default relative paths. Old small configuration, baselines, bundles and historical results remain frozen solely for explicitly identified historical reproduction. B/C integration, the HTTP model lifecycle and processing_ready=false status are unchanged.

## Core workflow

Upload English meeting audio, identify speech intervals, text and speakers, merge timestamped transcripts, and generate summaries, decisions and action items with evidence links. Users can filter by Speaker, replay the original recording and export results.

| Module | Owner | Goal |
| --- | --- | --- |
| Whisper medium | A | Fine-tune and compare WER |
| ECAPA-TDNN | B | Fine-tune, cluster, and evaluate DER and speaker count |
| Lightweight VAD | C | Train and compare Precision/Recall/F1 against an energy baseline |
| Shared backend and alignment | A | One FastAPI service, SQLite, original recording times and version management |
| Final transcript merging | B | Match word times to speaker intervals and preserve uncertainty markers |
| Web interface and export | B | React, playback, filtering, source navigation, export and summary retry interfaces (transferred from C on 2026-10-21) |
| Summary | C | External LLM API, server-side source checks and long-recording chunking |

## Scope boundaries

The first version handles uploaded recordings with anonymous Speaker labels within each recording. Live meeting integration, cross-meeting identity, real-name recognition and separate-track recovery for overlapping speech are future extensions. Data uses the AMI scenario-only development subset: train ES2002/ES2005, dev ES2011, test ES2004, each a/b/c/d, with the single Array1-01 distant channel. See the [data guide](../SystemCode/data/README.md).

Summaries must reference segments in the current transcript; unknown owners/deadlines stay null. Select models, VAD thresholds and clustering settings on the validation set; use the test set for final evaluation.

## Early-stage record (historical; current status above)

Shared configuration/DTOs, one FastAPI service, SQLite/file/version persistence, HTTP upload/query, real audio preparation, 16 shared AMI meetings and internal six-stage orchestration are implemented. Whisper ASR, CTC word alignment and standalone model bundles/inference entry points are available for handover; B/C standalone modules are delivered, while real service assembly, the HTTP model lifecycle and the full user workflow await integration. See the [implementation plan](IMPLEMENTATION_PLAN.md) and [standalone inference guide](../SystemCode/models/inference/README.md).

## Frozen options and early integration arrangements (historical; current status above)

Engineering defaults freeze WAV/FLAC/MP3/M4A uploads, 1–2 channels, 8–96 kHz, 3600 seconds/200 MiB, internal 16 kHz mono and original-recording seconds. Actual decoding support follows the audio implementation stage. API/result schema version is 1.0.0; see the [public contract](API_CONTRACT.md). The AMI subset and room microphone are frozen; stage 9 standalone alignment fixes pretrained Wav2Vec2/CTC without changing public configuration shape. C's VAD network/features/selected threshold and B's selected embedding model/clustering threshold are frozen by their standalone candidates and model.lock.json. Remaining work includes joint calibration/acceptance with real predicted inputs, summary provider/model selection and HTTP end-to-end integration. Do not use reference-input component metrics to claim full-system acceptance. Shared configuration null values neither override module locks nor mean selected candidates remain unimplemented.

## Repository delivery boundaries

GitHub stores application/integration code, necessary tests, CI, configuration and operating handover instructions. Standalone accuracy-improvement experiment code, per-run documents and results stay local; per-run experiment reports are not repository deliverables. Do not write the final report at this stage; summarize the full model-adjustment process after integration. Data and weights remain in ignored Dataset; the test set is not used for tuning.
