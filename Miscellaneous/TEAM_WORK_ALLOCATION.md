# MeetTrace team responsibilities and interface handoffs

2026-10-28 delivery status: explicit `--model-services` connects real TCN VAD, frozen medium/v5 full-recording ASR/global CTC, and B's speaker/word merge. Independent `--summary-services` connects real summarization and retries. OpenAI `gpt-6-luna` / reasoning `none` passed functional checks on several short samples. Normal startup still only prepares audio and stops at queued/vad. Full-meeting summary semantics, broad quantitative quality evaluation, and cross-environment handoff await acceptance; the local turn/segment candidate is outside this release.

Older dated/numbered statements about unfinished integration record historical boundaries. Current behavior follows this opening update, the [backend guide](../SystemCode/backend/README.md), and the [inference guide](../SystemCode/models/inference/README.md).

Summary integration supplement: A connected C's source-validation service through independent `--summary-services`, frozen non-secret configuration, a terminable summary worker, and a shared full/retry gate. It is disabled by default and supports summary-only HTTP for existing transcripts. The user selected OpenAI `gpt-6-luna`/reasoning `none` for initial validation; keys come only from the server environment. At this historical stage no local key was configured or real provider request sent. Only offline validation was complete; this neither changes C's summary-quality/manual-evidence responsibilities nor justifies a final report.

2026-10-28 integration supplement: A connected frozen medium/v5 full-recording ASR + global CTC, C's real TCN VAD, and B's speaker/word merge to explicit HTTP model mode, a durable queue, and terminable workers. Normal startup still only prepares audio. Without summaries, transcripts remain with partial_success. Health 1.2.0 reports transcription and summarization separately. Limited local real-GPU/HTTP acceptance covers one full meeting, short speech, silence, and cancellation/restart recovery. Model-quality benchmarks, LLM acceptance, and cross-platform acceptance remain pending. Responsibilities are unchanged; A's local turn/segment candidate is disabled. Older pending-integration text remains historical; current entries are in the [backend guide](../SystemCode/backend/README.md).

Route handoff does not change ownership: A owns the local turn/segment candidate and integration; B retains speakers, old word merge, frontend/exports; C retains VAD/summaries. Candidate code is unpublished and the real full chain unaccepted. See [processing routes, prerequisites, and validation boundaries](A_PROCESSING_ROUTES.md).

**2026-10-25 current default:** subsequent ASR uses fine-tuned Whisper medium full/update 252 with frozen v5 bounded decoding controls. Public entry/default relative paths are in inference README. Old small configs, baselines, bundles, and results stay frozen for explicit historical reproduction. B/C integration, HTTP model lifecycle, and processing_ready=false were unchanged at that stage.

Created 2026-10-12; updated 2026-10-25. Historical status: public contracts v1.0.0, SQLite/file/version storage, uploads/queries, audio preparation, 16 shared AMI meetings, and internal orchestration implemented; independent A/B/C modules delivered. Current medium/v5 default is above. HTTP model lifecycle was unconnected, local turn/segment candidate unpublished, real full chain unaccepted.

**2026-10-21 historical progress (old small initial run, not current medium):** Whisper fine-tuning completed 3 epochs/198 updates; best on 4 dev meetings: epoch1 WER 30.0305% (native baseline 38.0598%; test unused then). These retain the original reporting basis and describe neither current defaults nor local candidate quality.

Scope: small uploaded English meetings; VAD, transcription, diarization, word alignment, source-linked summaries, browser playback/export. Train lightweight VAD; fine-tune Whisper medium and ECAPA-TDNN speaker encoder; summarize through an external LLM API.

Following MRP, you are provisionally A; others B/C, names pending. Each owns a model: A Whisper medium, B ECAPA-TDNN, C lightweight VAD. A also owns shared data/backend/integration; B clustering/word attribution/React/playback/export/summary-retry/user guide; C VAD/summaries/source checks. Directories/interfaces/acceptance below are agreements; completion is recorded separately.

**2026-10-21 change:** B took C's React frontend (former C3/C4, UI of C6, C8 export converters/buttons) and implemented summary-retry/export HTTP. These became B8–B12. C retained VAD, LLM summaries, server source checks, long recordings, user guide, summary evaluation. See [B's work summary](B_WORK_SUMMARY.md).

**2026-10-27 change:** user guide (former C8) moved to B13; B maintains guide/screenshots with UI. C retains VAD, LLM summaries, server source checks, long recordings, summary evaluation.

## 1 Team responsibilities

| Member | Required model | Supporting work | Final deliverables |
| --- | --- | --- | --- |
| **A: you** | **Whisper medium: ASR fine-tuning** | AMI split/preprocessing/word alignment; FastAPI/SQLite/orchestration; integration/report/submission | ASR training/inference, WER, word transcripts, manifests, backend, full flow |
| **B: name pending** | **ECAPA-TDNN: speaker encoder fine-tuning** | Embeddings/hierarchical clustering/count/word attribution; C intervals/A word times; React upload/progress/transcript playback/summary navigation/export; retry/export endpoints; guide | Speaker model/inference, attributed transcripts, DER/count experiments, complete website, exports, guide, algorithm/UI chapters |
| **C: name pending** | **Lightweight VAD training** | Speech/silence labels, energy baseline; external-LLM summaries, server source checks, long-recording chunks | VAD model/inference, Precision/Recall/F1 comparison, summaries, manual evaluation/demo assets |

Each prepares model data/labels, trains/fine-tunes, tunes on dev, integrates inference, evaluates; retain configs/logs/weights/baselines/experiment records. Handoff includes runtime config/acquisition; consolidate report chapters after integration. A maintains splits; each generates samples from them. A coordinates; owners fix module defects. B/C need neither another backend nor completed training to begin.

## 2 A's work packages

| ID | Module | Tasks | Deliverables | Acceptance/handoff |
| --- | --- | --- | --- | --- |
| A1 | Scope/interfaces | Inputs/formats/duration/time/states/versions/fields; fixed examples | Guide/dictionary/success/failure fixtures | Shared B/C fields/original timeline; mocks labeled |
| A2 | Shared split | Public AMI split; keep series together; participant overlap/coverage audit | Sources/train/dev/test manifests/participant audit | Freeze before crops; same test list; verifiable scale |
| A3 | Audio/annotations | Decode/channel selection/resample; speech/transcript annotations; crop-to-original mapping | Scripts/metadata/readers/clip index | Agreed room microphone at end-to-end test; individual channels/manual labels never identity hints |
| A4 | Whisper fine-tuning | Pretrained medium; same-split training; configs/logs; quality/runtime | Train/infer/weights or guide/examples/WER | Same inputs/normalization; no assumed improvement |
| A5 | Word alignment | Existing forced alignment; text/audio alignment; original times; silence/failures | WordTimeline/service/mapping | B receives text/times/status; explicit failures, no fabricated times |
| A6 | Backend/storage | FastAPI/config/SQLite/files/routes/errors; upload/status/results/audio/export foundations | Backend/DB/startup/shared queries | Original/intermediates queryable; server keys; refresh persistence |
| A7 | Orchestration/versions | C VAD; ASR/speakers/merge/summary; stages/versions/failures; summary retry | Service/logs/versioning | Failure keeps transcript; retry no retraining/new meeting; new transcript stales summary |
| A8 | Integration/delivery | A/B/C connection; end-to-end/timing; report/models/data/submission | Records/install/report/checklist | Reproducible guide; report/UI/video agree; defects to owners |

**A to B:** frozen manifests/readers/original audio/metadata/word transcripts/mocks/ASR-alignment versions. C's predictions pass through A's pipeline.

A step-9 standalone alignment: `SystemCode/models/alignment/`, pinned pretrained CTC and AlignmentService/CLI, not a new team-trained model. B receives original WordTimeline word IDs/text/order and independent alignment_version. Failed words have two null times; aligned only means a candidate passing frozen acoustic gates; attribution/merge preserves review semantics. This step implements neither B/C model. Their modules are delivered; HTTP lifecycle was historically unconnected.

**A to C:** frozen manifests/standard audio/speech readers/mapping; upload/query/progress/original URLs/storage/queries/common errors/mock meeting-transcript fixtures.

## 3 B's work packages

| ID | Module | Tasks | Deliverables | Acceptance/handoff |
| --- | --- | --- | --- | --- |
| B1 | Speaker samples | A manifests/AMI identities to clearly labeled non-overlap clips; duration/count | Scripts/labels/statistics | Inherit meeting split; no random re-split/test fine-tuning/tuning |
| B2 | ECAPA-TDNN | Pretrained/fine-tuned encoder; loss/config/model; dev selection | Train/infer/model/logs | Embeddings; clustering makes labels; pretrained comparison retained |
| B3 | Windows/embeddings | Short windows within C predictions; original positions | Config/service/time-indexed output | Explicit short reply/no-window handling; original-time traceability |
| B4 | Clustering/count | Similar embeddings to meeting speakers; dev threshold; Speaker 1 labels | Module/threshold guide/SpeakerTimeline | Automatic count; no true count at final test; recording-local labels |
| B5 | Word attribution | A WordTimeline overlap with speakers; same-speaker merge; overlap/uncertainty | Merge/TranscriptResult/uncertainty | No single speaker for large ASR blocks; nullable unknown plus playback notice |
| B6 | Evaluation | Same inputs/scoring for encoders; DER/count; noise/overlap/short replies | Raw tables/plots/failures/reproduction | Frozen clustering; DER collar/overlap rules; reference for scoring only |
| B7 | Integration/technical guide | A pipeline; color/filter fields; model/clustering/attribution/experiments | Services/examples/tests/report/video | Direct display/filter; stable same-revision IDs; original positions |
| B8 | React/upload (former C3) | Navigation/API/generated types/upload/list/progress/errors | Frontend/pages/status/design | Processing/success/partial/failure distinct; ID recovery after refresh |
| B9 | Transcript/playback (former C4) | Times/Speaker/filter/click playback/uncertainty/overlap | Transcript/player/timeline/filter/navigation | Original positions; no real-name anonymous labels; visible uncertainty |
| B10 | Summary/sources (former C6 UI) | Points/decisions/actions; saved transcript source times/player; failed/stale retries | Cards/navigation/retry | No summary-generated playback times; mocks labeled; transcript survives |
| B11 | Export (former C8 export) | JSON/text conversion/selection/download/buttons | `meettrace_backend/exports/`, routes/cards | Speakers/times/summaries/sources; transcript despite summary failure; immutable version links |
| B12 | Summary retry | `POST /summary/retry` on A tasks/storage; sync claim/background summary-only | `summary_retry.py`, `Pipeline.claim_summary`/`finish_summary`, explicit `--demo-services` | Immediate conflicts; no repeated speech models; honest not-ready without service |
| B13 | Guide (former C8, since 2026-10-27) | Install/startup/steps/screenshots/errors; maintain with UI | `ProjectReport/INSTALLATION_AND_USER_GUIDE.md`, `ProjectReport/images/user-guide/` | Matches UI; upload/playback/filter/retry/export; mock/reference screenshots labeled, not model results |

**B to A:** inference/merge/config/weight acquisition/scoring/failures/dependencies; frontend/export/retry routes (A reviews public entries); guide.

**B to C:** `create_app(summary_services=...)`/retry semantics; UI field feedback; screenshots/recordings for evaluation. UI needs no embeddings.

## 4 C's work packages

| ID | Module | Tasks | Deliverables | Acceptance/handoff |
| --- | --- | --- | --- | --- |
| C1 | VAD data/baseline | A split/speech annotations to frame labels; class balance; energy baseline | Scripts/statistics/baseline/interval examples | Meeting split inherited; no random re-split; same scoring |
| C2 | VAD training/evaluation | Lightweight network; dev model/threshold/postprocessing; inference; Precision/Recall/F1 | Train/infer/evaluate/model/config/logs/baseline/chapter | Test only final evaluation; original times; silence empty; no timeline reset |
| C3 | ~~React/upload~~ | To B on 2026-10-21; B8 | — | — |
| C4 | ~~Transcript/playback~~ | To B on 2026-10-21; B9 | — | — |
| C5 | Summaries | External LLM in A backend; transcript IDs/speakers/times; points/decisions/actions | Backend/prompts/structured output/call-retry guide | Actions text/nullable owner-deadline/source IDs; unknown null; clear API failures |
| C6 | Source checks | IDs exist in current revision; reject/repair invalid references (B10 UI/navigation done) | Validator | No invented playback times; check link validity and semantic correctness separately |
| C7 | Long recordings | Chunk segments beyond context; preserve IDs; reconcile duplicates/conflicts | Chunk/consolidation flow/length config/examples | No silent tail truncation; actions trace to original; consistent Speaker labels |
| C8 | ~~User guide~~ | To B on 2026-10-27; B13 | — | — |
| C9 | Summary/UI evaluation | Manual points/decisions/actions/owners/deadlines/citations; upload/playback/filter/retry/export | Sheets/UI records/chapter/recordings | Fixed test list; successes/failures; citation existence and support |

**C to A:** VAD baseline/model/SpeechIntervals/version/evaluation; summary service/LLM config/dependencies/API failures/end-to-end results.

**C to B:** predicted intervals/versions/silence/short replies; SummaryService (`Services.summary`, `create_app(summary_services=...)` retry); summaries affected by attribution errors. C does not redo attribution.

## 5 Code and shared-file ownership

Directories exist; business modules develop incrementally. A maintains shared files; B/C supply configs/table definitions/dependencies for consolidation.

| Path/content | Owner | Rules |
| --- | --- | --- |
| `SystemCode/data/` and manifests | A splits; each generates samples | B samples/C labels reference one manifest; never overwrite splits |
| `SystemCode/models/asr/` | A | Whisper configs/weight paths/evaluation |
| `SystemCode/models/vad/`, `SystemCode/backend/meettrace_backend/vad/` (planned service) | C | Labels/train/infer/thresholds/evaluation |
| `SystemCode/models/speaker/` | B | Encoder/embeddings/guide |
| `SystemCode/backend/run.py`, `meettrace_backend.create_app`, shared config, `meettrace_backend/persistence/` | A | A registers B/C routes/services |
| `SystemCode/backend/meettrace_backend/audio/`, `alignment/`, `meetings/`, `pipeline/` | A | Inputs/word times/states/revisions |
| `SystemCode/backend/meettrace_backend/diarization/`, `transcript/` | B | Speaker intervals/final merge |
| `SystemCode/backend/meettrace_backend/exports/`, `summary_retry.py` | B | Read specified revisions in shared storage; no second DB; A's `meetings.py` registration/public-entry review |
| `SystemCode/backend/meettrace_backend/summary/` (planned service) | C | SummaryService for pipeline/retry |
| `SystemCode/frontend/` | B since 2026-10-21, formerly C | API display on original timeline |
| Local `SystemCode/experiments/`, `Dataset/local-research/` | Each; not on GitHub | A WER/alignment/runtime; B DER/count/attribution; C VAD/summary; commit project regression tests |
| `ProjectReport/`, `Video/`, final package | A consolidates, all provide | Each writes methods/experiments/limits and presents own part |

## 6 Initial shared data interfaces

IDs are strings; audio times are seconds from original start with `[start_sec, end_sec)` intervals; sample rates use Hz. Modules define confidence/score meaning. Future processing timestamps use timezone-aware ISO 8601; no date fields yet. Crops/resampling/skipped silence still map to original time.

| Object | Producer/consumer | Core fields | Rules |
| --- | --- | --- | --- |
| **AudioRecord** | A to B/C | `meeting_id`, `audio_url`, `duration_sec`, `sample_rate_hz`, `channels`, `original_channels`, `is_demo` | Separate internal mono/upload channels; frozen AMI Array1-01 single far-field; ProcessingStatus separate |
| **SpeechIntervals** | C to A/B | `meeting_id`, `duration_sec`, `intervals`, `model_version` | Start/end seconds; ordered valid intervals; silence empty |
| **WordTimeline** | A to B | `meeting_id`, `duration_sec`, `transcript_revision`, `words`, `model_version`, `alignment_version` | `word_id`, `text`, times, `alignment_status`; failed times null, not fake zero |
| **SpeakerTimeline** | B to A/B | `meeting_id`, `duration_sec`, `speakers`, `intervals`, `model_version` | `speaker_id`/times; overlapping intervals allowed; count = speakers length; silence empty; B model.lock.json freezes clustering |
| **TranscriptResult** | B to A/C/frontend | `meeting_id`, `transcript_revision`, `speakers`, `segments`, model versions | `segment_id`, `text`, times, nullable `speaker_id`, `needs_review`, `overlap`; stable IDs within revision |
| **SummaryResult** | C to A/frontend | `meeting_id`, `transcript_revision`, `summary_revision`, `key_points`, `decisions`, `action_items`, `status` | `source_segment_ids` per item; nullable owner/deadline; owner not automatically real name |
| **ProcessingStatus** | A to frontend | `meeting_id`, `stage`, `status`, `error`, optional `progress_percent` | No unmeasurable percentages; summary failure may retain transcript/partial success |
| **ExportResult** | B through A storage to frontend | `meeting_id`, revisions, `format`, `download_url` | Matches current selected revisions; never silently pair old summary/new transcript |

Regeneration increments `transcript_revision`; summary references corresponding revision. Query original transcript for source playback times; validate LLM text and IDs.

## 7 Service and HTTP ownership

Use `/api/v1`; strict fields/time/version/request/response follow [public contract](API_CONTRACT.md) and exported schema. This table summarizes ownership only. Health/docs/OpenAPI and step-4 upload/queries exist; summary retry is registered (C real-service integration historically pending); JSON/TXT routes/converters (`meettrace_backend/exports/`) implemented. A owns shared services/result storage; B/C own their services. Prefer internal function/object sharing over duplicate uploads.

| Internal service | Owner | Caller | Input/output |
| --- | --- | --- | --- |
| AudioPreparationService | A | Pipeline | Original to standard audio/metadata/crop mapping |
| VADService | C | A pipeline | Audio to predictions for A ASR/B speakers |
| ASRAlignmentService | A | Pipeline | Audio/predictions to word text/times |
| DiarizationService | B | Pipeline | Audio/predictions to speaker intervals/count |
| TranscriptMergeService | B | Pipeline | WordTimeline + SpeakerTimeline to TranscriptResult |
| SummaryService | C | Pipeline/retry | Current transcript to source-linked summary |
| ExportService | B | Export | Saved specified revisions to JSON/text (`exports/`) |

| HTTP interface | Owner | Caller | Behavior |
| --- | --- | --- | --- |
| `GET /health` | A | Frontend/startup | Service/component readiness |
| `POST /meetings` | A | Frontend | Upload/create ID/submit job |
| `GET /meetings` | A | Frontend | List/states/revisions |
| `GET /meetings/{id}` | A | Frontend | Info/stages |
| `GET /meetings/{id}/status` | A | Frontend | ProcessingStatus, including undecoded/failed |
| `GET /meetings/{id}/audio` | A | Frontend | Original/stream with seeking |
| `GET /meetings/{id}/transcript` | A; B result | Frontend | Saved attributed transcript/uncertainty |
| `GET /meetings/{id}/summary` | A; C result | Frontend | Current transcript's summary/sources |
| `POST /meetings/{id}/summary/retry` | B route/background on A tasks/storage; C SummaryService | Frontend | Specified revision; no repeated completed speech models; implemented; 409 without service |
| `GET /meetings/{id}/export?format=...` | B selection/conversion; A storage | Frontend | Current-version validation/immutable URL; implemented |
| `GET /meetings/{id}/exports/{export_id}` | B | Frontend | Versioned JSON/text download; implemented |

Common errors include `code`, `message`, optional `details`. Distinguish format/size/missing/not-ready/version/model/summary-API failures. HTTP codes/DTOs frozen in step-1 [public contract](API_CONTRACT.md); service/business logic comes in subsequent tasks.

## 8 Evaluation responsibilities and conventions

| Evaluation | Owner | Comparison/check | Required record |
| --- | --- | --- | --- |
| VAD | C | Energy baseline/trained network | Precision/Recall/F1; frame length/threshold/scoring unit |
| ASR | A | Pretrained/fine-tuned medium; small history retained | WER/normalization/test meetings/version |
| Diarization | B | Same inputs/scoring for pretrained/fine-tuned | DER/count accuracy/clustering/collar/overlap rules |
| Word attribution | B; A alignment | Changes/short replies/overlap/alignment failures; review error coverage | Uncertain words/segments/error types/review coverage/precision/original positions |
| Summary | C; all manual review | Points/decisions/actions/evidence; reference vs predicted transcript if possible | Citation existence/support, owner/deadline correctness, omissions |
| Full app | A coordinates; B UI/speaker review; C VAD/summary review | Upload/process/filter/playback/retry/export | Success/failure/stage and total times/hardware/duration |

Dev selects models/thresholds/clustering; freeze before final test. Share channels/test manifest. Reference speech intervals must be labeled component experiments. End-to-end uses predicted VAD, never manual annotations as input.

## 9 Cross-module cases

| Case | A | B | C | Acceptance |
| --- | --- | --- | --- | --- |
| Multi-speaker | Decode/C VAD/text/word times/state storage | Diarize/merge | Speech intervals; summary/display/playback/export | Summary traces to text/audio |
| Single speaker/silence | Skip no-speech by VAD; no invented text | Empty silence/usable single speaker | Silence VAD; empty/single display | No invented silence decisions/actions |
| Speech after silence | Original/crop mapping | Same timeline | Original intervals/correct navigation | No early playback after crops |
| Short replies/overlap | Times/alignment failures | Mark overlap/uncertainty | Missed replies/playback advice/no forced owner | Explainable/localizable; uncertainty visible |
| Summary API down | Preserve audio/text; partial success | Saved results queryable | Failure/retry/transcript export | Readable/playable transcript |
| Invalid LLM source | Current version lookup | Stable IDs | Reject/repair; no link | No untraceable sources |
| New transcript | Revision/stale summary | New IDs | Show update needed | No old-summary/new-text mix |
| Context overflow | Full transcript | Full ordered segments | Chunk/preserve sources/check omissions | No silent tail loss |

Since 2026-10-21, C-column UI (empty/navigation/playback advice/retry/export/stale notice) belongs to B; C owns service behavior.

## 10 Development order and suggested dates

Suggested schedule for 2026-10-31 submission, adjustable for completed work. Interfaces/mocks first allow parallel work.

| Stage | Date | A | B | C | Completion |
| --- | --- | --- | --- | --- | --- |
| M0 Data/interfaces | October 12–13 | Split/fields/time/backend | Speaker/merge fixtures/scoring | VAD labels/intervals/UI fields/summary/export fixtures | Same meeting/result format |
| M1 Baselines/modules | October 14–18 | Pretrained ASR/alignment/upload/query; start Whisper training | Pretrained embeddings/clustering/attribution; start encoder training | Energy baseline/VAD training; mock core UI/summary | Three training entries; standalone modules; baseline transcripts |
| M2 Integration | October 19–23 | Pipeline/storage/Whisper versions | Speakers/merge | VAD; replace mocks; summary/playback/export | Three models; upload-to-summary-source playback demo |
| M3 Freeze/experiments | October 24–27 | ASR/WER/runtime | Encoder/clustering/DER/count/failures | VAD/threshold/F1/manual summary/UI tests | Comparisons/raw tables/plots/failures complete |
| M4 Report/submission | October 28–30 | ASR chapter/consolidation/guide/package | Speaker/experiment chapters/technical talk/guide/screenshots | VAD/app chapters/video | Clean reproduction; report/demo agree |
| Submission | October 31 | Check/submit team | Own module/personal checks | Own module/personal checks | Course team ZIP/individual report/Peer Review |

A prioritizes interfaces/mock output; A/B/C train Whisper/encoder/VAD. Schedule limited compute and record actual subsets/configs. C prioritizes VAD baseline/training before UI/summaries. If quality falls short, retain evidence and select demo version from validation.

## 11 Report, video, and final delivery

| Material | A | B | C |
| --- | --- | --- | --- |
| Report | Background/data/preprocessing/ASR/alignment/backend/timing/consolidation | Encoder/clustering/count/attribution/DER/limits/UI/export | VAD/F1/summary/source/manual evaluation/user flow |
| System/models | Backend/Whisper/config/install/startup | Speaker/config/infer/score/frontend/export/retry | VAD/train/infer/summary/instructions |
| Data | Sources/subsets/splits/ASR pairs/acquisition/preparation | Speaker sample/identity guide | VAD labels/statistics/summary evaluation samples/records |
| Video | Goals/data/Whisper/alignment/full flow/final file | Speaker/attribution/results/UI playback/filter/export | VAD/results/summary/sources/recording assembly |
| Individual report/Peer Review | Own contribution/reflection independently | Own contribution/reflection independently | Own contribution/reflection independently |

PRS requires runnable system, dataset material, final report, code/models/supporting files, slides for two presentations, and **10–15 minute final video**. Each submits **1–2 page individual report** and Peer Review; team materials form one ZIP. Do not reuse MRP video/submission rules.

Suggested A 4–5 minutes, B 3–5, C 3–5; total 10–15. Each provides method/real results/assets. C assembling footage does not write everyone's scripts/experiments; B provides website footage.

## 12 Options to freeze and references

| Item | Initial recommendation | Owner |
| --- | --- | --- |
| Names | You provisionally A; B/C pending | All |
| Models | A Whisper medium; B ECAPA-TDNN; C lightweight VAD; each train/infer/evaluate/document | Respective owners |
| Input | Frozen English WAV/FLAC/MP3/M4A; 1–2 channels, 8–96kHz, 3600 seconds/200MiB; internal 16kHz mono; step-5 decoding; backend limits | A; B UI |
| Scale | Feasible AMI subset; publish IDs/durations/annotation coverage | A; B identity/sample usability |
| Alignment | Existing tool; Whisper text/time mapping compatibility | A |
| VAD | Lightweight network/features; dev threshold/postprocessing/min speech | C; A/B downstream checks |
| Clustering/count | Dev threshold; no true test count | B |
| Overlap/uncertainty | Visible notices/unknown speakers; no promise of separate overlap tracks | B |
| Summary model/cost | Freeze API/length/retry/budget; record version | C; A config |
| Owner/deadline | Null without evidence; Speaker never automatically real name | C |
| Editing | Initial read/filter/playback; editing requires revision/summary regeneration design | A; B/C scope review |
| Export | JSON/text implemented; other formats time-dependent | B; A storage |

References:

- [MRP team responsibilities/interfaces](https://github.com/HUERJI-code/IRS-PM-2026-08-17-AIS08FT-GRP-Group7-RoadGuard/blob/main/Miscellaneous/TEAM_WORK_ALLOCATION.md): structure/A coordination.
- [MeetTrace English proposal](../ProjectReport/Proposal/MeetTrace_ProjectProposal_English.docx).
- [MeetTrace revised first presentation](../ProjectReport/Presentations/MeetTrace_First_Presentation_15min_v6.pptx): scope/models/architecture/evaluation.
- [PRS Practice Module requirements](requirements/PRS-Practice-Module-7.0-FT.pdf): page 8 dates, page 9 technical requirements, pages 15–16 team/individual delivery.

Actual implementation supports course coverage: supervised training/unsupervised clustering cover learning; VAD/Whisper/encoder cover ML/deep learning; audio/meeting understanding cover perception/meaning. Final report uses runnable features/comparisons/evidence.

Step-1 handoff: TranscriptResult Segment is multiword with segment_id, not necessarily one word_id; word identity exists only in WordTimeline.word_id. Unknown/overlap/uncertain requires needs_review=true; uncertain/overlap give reasons. AudioRecord.is_demo marks mock data. Later outputs use contract fields.

Shared persistence is SystemCode/backend/meettrace_backend/persistence/. audio/, diarization/, transcript/, exports/, summary_retry.py implemented; alignment/summary business directories planned. Step-4 routes meettrace_backend/meetings.py; bounded parser uploads.py; step-5 audio/ runner does not run model pipeline.

Step 6 froze Scenario-only development subset (train ES2002/ES2005, dev ES2011, test ES2004, each a/b/c/d) and Array1-01 single far-field input. Real local prepare/validate passed. B/C use [data reader](../SystemCode/data/README.md) references/original timeline and inherit meeting splits. VAD references union transcriber segments containing lexical content; speaker references retain overlap. Real sources have 13 bad nonlexical events and 1 bad nonlexical-only segment explicitly audited/excluded. Model owners later implement crops; end-to-end input only audio.

Step 8 added standalone pretrained Whisper small baseline/Recognition adaptation; see ASR README. Not registered in HTTP lifecycle; real full flow historically pending. The 19 public schema/config shapes unchanged.

## Early handoff and submission rules (opening updates govern historical status)

A bundle/ASR/AlignmentService/CLI: [inference guide](../SystemCode/models/inference/README.md). B speaker/merge/frontend/export/retry implemented ([B work summary](B_WORK_SUMMARY.md)); C continues VAD/summary against contract. HTTP lifecycle/end-to-end integration historically unfinished. Accuracy code/dedicated tests/per-round reports/results stay local. No final report at that stage; consolidate model-adjustment history after integration.
