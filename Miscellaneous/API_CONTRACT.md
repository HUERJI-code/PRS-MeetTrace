# MeetTrace public contracts: existing results v1.0.0 + independent health v1.2.0

## Additive model startup status

`GET /api/v1/model-status` reports background speech-model preparation. It does not change the health 1.2.0 contract, trigger downloads, or load models. The strict response has three fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `state` | string enum | `disabled`, `preparing`, `downloading`, `verifying`, `loading`, `ready` or `failed` |
| `downloaded_bytes` | nonnegative integer | Bytes received during this startup's A-bundle download |
| `total_bytes` | positive integer or null | Selected asset sizes plus manifest size; null when no download is needed or scheduled |

The frontend calculates download percentage only when a positive total is available. Download completion is followed by verification and runtime loading; only a successful runtime probe produces `ready`. Missing B assets or runtime dependencies can still cause `failed` after A's download. Existing bundles are checked offline. This status contains no paths, credentials or provider exception text. Clients poll during preparation and stop at a terminal startup state; reload after a server restart. Health remains the source for current component availability.


## 2026-10-28 current model mode

Explicit HTTP model mode connects real TCN VAD, frozen medium/v5 full-recording ASR + Robust global CTC, and B speaker/word merge in one backend. Default startup only prepares audio and stops at queued/vad. This entry does not enable A's local turn/segment candidate or include LLM integration/full real-model quality acceptance.

Both HealthResponse version fields and OpenAPI `info.version` are **1.2.0**. `processing_ready` is strictly boolean: true only when database, audio preparation, and transcription worker are ready. `capabilities.summary` reports independently; transcription readiness does not imply summary availability. Without models, processing_ready=false. Model mode without summary configuration reports summary=not_ready; default disabled-model mode reports not_implemented. Existing 1.0.0 results/configuration/mock fixture structures are unchanged.

Without summary services, real/silent transcripts are saved, then enter `partial_success/summary`, `summary_status=failed`, `summary_revision=null`, current summary null. GET transcript, original audio, and transcript export remain available. GET summary returns 502 summary_failed; POST summary/retry returns 409 result_not_ready. Empty SummaryResult or mocks must not impersonate a configured service.

| New route | Request/response |
| --- | --- |
| POST /api/v1/meetings/{meeting_id}/cancel | Path ID, no query. A cancellable model task returns 202 AcceptedResponse: cancellation registered; keep polling status. Missing meeting: 404 meeting_not_found. Terminal/no cancellable model task: 409 result_not_ready/version_conflict. Invalid ID/query: 422 invalid_request. |

Cancellation never prematurely reports a running worker as stopped. The owner publishes terminal status after child exit: failed/processing_failed without saved transcript; partial_success/summary and summary_failed with one. Existing error.code enums stay unchanged; error.details.reason gives processing_cancelled, processing_timeout, processing_interrupted, or summary_not_configured; disabled summaries use summary_not_configured. Published transcripts/history remain. Shutdown terminates workers and awaits resource release before closing DB. Unpublished transcription may resume checkpoints after restart with identical input/service versions/request key. Cancellation/hard timeout never automatically retries with a new request; full replay never creates another revision for an already published transcript.

Step-2–9 statements below about unconnected models/health1.1.0 preserve historical contracts. Current behavior follows this section and the [backend guide](../SystemCode/backend/README.md).

2026-10-14: A step 1 frozen. Step-1 objects/meeting interfaces remain 1.0.0 designs. Step-2 foundation HTTP and health/docs/OpenAPI, step-4 upload/common queries, SQLite/internal file/version storage, step-5 real audio decode/normalization runner, step-7 internal orchestration/explicit mock CLI/separate summary retry were implemented. HTTP summary retry and JSON/TXT export are implemented below; real models were historically not implemented. B/C can develop independently using DTOs, JSON Schema, and fixtures.

## Shared configuration

[Configuration](../SystemCode/config/project.example.json) is strictly validated by `meettrace_contracts.config.load_config`. These initial engineering defaults may change with a new contract version; they are not model-performance claims.

| Item | Frozen value |
| --- | --- |
| API prefix | `/api/v1` |
| Upload container/codec | WAV (PCM), FLAC, MP3, M4A (AAC); one audio stream, no video; extension/MIME never replace decoding validation |
| Original uploaded audio | 1 or 2 channels, 8,000–96,000 Hz; positive duration, maximum 3,600 seconds; content maximum 209,715,200 bytes (200 MiB) |
| Internal standard audio | 16,000 Hz mono PCM16 WAV; stereo arithmetic-mean downmix before resampling; retain original/timeline |
| Time | Finite nonnegative seconds from original start; `[start_sec,end_sec)`, `end_sec > start_sec`, within original duration |
| Contract/result schema | `contract_version=1.0.0`, `result_schema_version=1.0.0` |
| Text/identity | English; JSON snake_case; 1–128 character alphanumeric/underscore/hyphen IDs starting alphanumeric |

16kHz mono matches [official Whisper loading code](https://github.com/openai/whisper/blob/main/whisper/audio.py) and [official SpeechBrain ECAPA model card](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) input requirements (verified 2026-10-14). Formats/60 minutes/200MiB are engineering choices; Whisper's model window is not a total-recording limit. Step 5 validates/decodes with FFmpeg libraries bundled in pinned PyAV18.1.0 wheels; no system FFmpeg CLI required. Backend README details container editing/codec limits; these extensions do not guarantee every media file is supported.

Upload channels differ from AMI microphone selection. Step 6 froze Scenario-only development subset (train ES2002/ES2005, dev ES2011, test ES2004, each a/b/c/d); `data.microphone_channel=Array1-01`, `data.partition_manifest=SystemCode/data/ami.selected.json`. Only existing config values change; all 19 public schema shapes remain. Real preparation/reference semantics: [data guide](../SystemCode/data/README.md). Alignment tools, VAD structure/thresholds, clustering threshold, summary API model/budget remain later-task decisions.

## Objects and validation

Authoritative models: [meettrace_contracts](../SystemCode/backend/meettrace_contracts/__init__.py). Exported [JSON Schema](../SystemCode/config/contracts.schema.json) and [mock fixtures](../SystemCode/config/contract.examples.json) are generated from code. Use `model_validate_json` for JSON and strict `model_validate` for Python. Unknown fields, numeric strings, and nonfinite numbers are rejected. Defaults are contractual; undefined fields must not silently expand.

JSON Schema covers types/enums/ranges, **not Python cross-field/cross-object checks**. Validate internal objects with models; summaries/exports also require `validate_summary`/`validate_export` or result-containing `MeetingDetail`. Frontend schema-only validation cannot establish reference validity. Validation performs no inference/state transitions/evidence-semantic judgment.

| Object | Required information/constraints |
| --- | --- |
| AudioRecord | meeting_id, title, original_filename, format, upload_bytes, duration_sec, original sample rate/channels, internal rate/channels, audio_url, is_demo; decoded metadata, not upload-202 response |
| SpeechIntervals | meeting_id, duration_sec, model_version, intervals; original times, sorted/non-overlapping; silence empty |
| WordTimeline | meeting_id, duration_sec, model_version, alignment_version, transcript_revision, words; unique word_id, known times sorted by start |
| SpeakerTimeline | meeting_id, duration_sec, model_version, speakers, intervals; unique speaker_id/label; overlap/unknown attribution allowed |
| TranscriptResult | meeting_id, duration_sec, model_version, transcript_revision, language, speakers, segments; unique segment_id; multiword turns allowed, no single word_id requirement |
| SummaryResult | meeting_id, transcript_revision, summary_revision, model_version, status=completed, key_points, decisions, action_items; globally unique item_id; nonempty distinct references |
| ProcessingStatus | meeting_id, stage, status, summary_status, transcript_revision, summary_revision, nullable progress_percent/error; unknown progress null, never invented |
| ExportResult | meeting_id, transcript_revision, nullable summary_revision, format=json/txt, download_url; matches selected versions |
| ErrorResponse | code, message, nullable details (string key/value), request_id; no keys/internal paths/stacks |

All public objects/internal results have two version fields (existing objects 1.0.0, added health 1.1.0). Request DTOs UploadMetadata/ListRequest/SummaryRetryRequest/ExportRequest need no result-version fields. AcceptedResponse/MeetingDetail/MeetingListResponse are initial response models.

Word/Segment contain text, alignment_status, start_sec/end_sec. `aligned` requires paired valid times; `failed` requires both JSON `null`. Failed words retain text/order, never fake zero seconds. Known intervals remain within duration_sec; overlapping transcripts allowed, sorted by known start. UI provides no playback jump without valid times.

Speaker labels such as `Speaker 1` are meeting_id-local, never cross-meeting identity/automatic real names. Unknown speaker_id is null; unknown, uncertain, overlap, or failed alignment requires `needs_review=true`. Unknown action owner/due_date is null, not empty/guessed; deadlines retain evidence-backed wording, not forced dates.

Each transcript regeneration increments transcript_revision; segment_id stable within revision, not guaranteed across revisions. Summary generation/retry increments summary_revision bound to explicit transcript_revision. References must exist there. Playback time comes from that transcript; summaries have no time fields. Regeneration leaves old summary historical, current summary null, summary_status=stale, summary_revision=null. Public validation rejects old summaries in current details/exports; historical storage/state updates belong to later orchestration.

## States and empty results

status: queued, processing, completed, partial_success, failed. stage: upload, audio, vad, asr, alignment, speaker, transcript, summary, done. summary_status: not_started, queued, processing, completed, failed, stale.

- queued/processing may lack results; error=null.
- completed requires stage=done and current transcript/summary revisions.
- Successful silence returns empty intervals/words/speakers/segments/summary arrays, still versioned; no invented points.
- failed has error; transcript_revision=null if no current transcript. Summary failure never deletes saved transcripts.
- Summary failure: partial_success, summary_status=failed, nonnull transcript revision, summary_revision=null, error.code=summary_failed. Transcript GET/export still succeed.
- Alignment failures retain null times/review notices; later pipeline policy decides overall failure.

Fixtures have `synthetic=true`; AudioRecord `is_demo=true`; model_version mock/no-speech markers. They establish neither model performance nor service acceptance.

## HTTP design

All table paths use `/api/v1`. JSON Content-Type is application/json, UTF-8, except binary downloads. JSON errors use ErrorResponse; success is not wrapped in arbitrary `data`. Step 4 implements upload/list/detail/status/audio/transcript/summary (audio requires decoded metadata). Retry/export implementations are below; before registration their foundation response was 404 invalid_request.

| Method/path | Request | Success | Main errors |
| --- | --- | --- | --- |
| POST /meetings | multipart/form-data; exactly one required file; optional title (filename default), language=en; UploadMetadata. Limit counts file content, not multipart overhead | 202 AcceptedResponse: meeting_id, queued ProcessingStatus, status_url; no decoded AudioRecord yet | 413 upload_too_large; 415 unsupported_audio; 422 invalid_request |
| GET /meetings | query offset=0, limit=20 (1–100); ListRequest | 200 MeetingListResponse: items meeting_id/title/processing, total/offset/limit; descending creation time then ascending meeting_id | 422 invalid_request |
| GET /meetings/{meeting_id} | Path ID | 200 MeetingDetail: audio, processing, nullable transcript/summary; before decoding use status, detail 409 | 404 meeting_not_found; 409 result_not_ready |
| GET /meetings/{meeting_id}/status | Path ID | 200 ProcessingStatus, including failed jobs reported in object | 404 meeting_not_found |
| GET /meetings/{meeting_id}/audio | Original upload; optional Range: bytes=start-end, single range | 200 original/206 range; actual container MIME, Accept-Ranges: bytes, Content-Length; 206 Content-Range; no normalized audio needed | 404 meeting_not_found; 409 result_not_ready; 416 range_not_satisfiable with Content-Range: bytes */length |
| GET /meetings/{meeting_id}/transcript | Current only, no historical revision query | 200 TranscriptResult; silence 200 empty | 404 meeting_not_found; 409 result_not_ready; 422 processing_failed without readable transcript |
| GET /meetings/{meeting_id}/summary | Current only, no historical revision query | 200 SummaryResult; silence 200 empty arrays | 404 meeting_not_found; 409 result_not_ready/version_conflict (old summary); 502 summary_failed |
| POST /meetings/{meeting_id}/summary/retry | application/json SummaryRetryRequest, required transcript_revision | 202 AcceptedResponse; summary-only, no speech models; failed/stale retry, no duplicate meeting | 404 meeting_not_found; 409 result_not_ready/version_conflict (changed revision/running/completed summary); 422 invalid_request |
| GET /meetings/{meeting_id}/export | ExportRequest query: format=json/txt, required transcript_revision, optional summary_revision | 200 ExportResult with same-origin download_url; omitted summary_revision means transcript only | 404 meeting_not_found; 409 result_not_ready/version_conflict; 422 invalid_request |
| GET /meetings/{meeting_id}/exports/{export_id} | Immutable URL from selection | 200 application/json or text/plain; charset=utf-8; Content-Disposition: attachment; readable-v1 uses concise document/text; old URLs retain ExportDocument/original text | 404 meeting_not_found (meeting/export absent) |

Retry has no default body revision; export versions cannot default, preventing click-time transcript replacement races. Later storage handles concurrency/task locks. URLs are same-origin relative, not invented external audio/download addresses. Suggested original MIME: WAV audio/wav, FLAC audio/flac, MP3 audio/mpeg, M4A audio/mp4; actual metadata is authoritative. Range never resets timeline.

Additional errors: asynchronous decoding records 422 duration_exceeded/audio_decode_failed inside failed status, never retroactively changes returned 202. Models fail with processing_failed; unknown exceptions 500 internal_error. Explicitly parse HTTP parameter text into integers before strict validation; do not enable DTO coercion.

## Version compatibility and acceptance

/api/v1 is the HTTP major version; the two 1.0.0 fields identify exact structures. Adding/removing/changing fields/enums/defaults requires updated contract/schema/fixtures/callers. Independent new objects may use a new version while retaining existing exact versions/shapes; never silently make strict consumers accept unknown fields. Per-meeting result revisions are independent of schema versions.

Acceptance at this step: configuration validated; nine public object types and initial requests/responses defined; normal/silent/processing-failure/summary-failure fixtures validated; offline tests cover boundaries/time/attribution/references/versions/schema drift. No audio/model downloads or paid APIs. Commands: [backend guide](../SystemCode/backend/README.md). Remote CI/merge follows this PR; local tests are not online-service validation.

## Step 2 implemented foundation HTTP contracts

Added HealthResponse with independent contract_version/result_schema_version=1.1.0; existing Wire/DTO/config/fixtures remain 1.0.0. OpenAPI info.version=1.1.0 identifies the then-current API collection. Schema export appends HealthResponse; frozen-hash regression tests check existing types without making old consumers accept new fields.

| Route | Actual behavior |
| --- | --- |
| GET /api/v1/health | 200 HealthResponse; service=MeetTrace, status=ok, backend=ready, processing_ready=false; capabilities always database/audio/vad/asr/speaker/summary. database ready after lifespan initialization and real schema/FK checks; audio ready only with decoder foundations/runner, otherwise not_ready; models not_implemented with detail |
| GET /docs | 200 Swagger UI for actual routes; FastAPI default CDN assets |
| GET /openapi.json | 200 actual OpenAPI; health and step-4 upload/query paths; HealthResponse/public ErrorResponse |

CapabilityStatus allows ready/not_ready/not_implemented for future readiness checks. Step-3 health checks SQLite schema/FKs/connection; unavailable DB not_ready. Step-5 runner determines audio readiness honestly; models/summaries historically not_implemented. Health 200 means foundation alive, not processing available. No extra probes/mock-result routes.

Every foundation response includes X-Request-ID. Reuse one input of 1–64 alphanumeric/underscore/hyphen characters starting alphanumeric; otherwise generate req_ plus 32 random hex characters. Error body request_id matches header. Unregistered 404/405 return invalid_request; 405 retains Allow. Validation 422 is invalid_request; unexpected 500 internal_error. Other valid HTTP exception codes stay; 4xx invalid_request/5xx internal_error. Case-insensitive header allowlist only: Allow, WWW-Authenticate, Proxy-Authenticate, Retry-After, Accept-Patch, Accept-Post, Cache-Control, Vary. Drop old entity metadata/framing/other headers; JSONResponse sets Content-Type/correct Content-Length; outer boundary sets X-Request-ID. Never echo arbitrary detail, input/body/ctx, or stacks.

Default entry 127.0.0.1:8000; missing/invalid config fails startup explicitly. Commands/settings/logging/background-failure limits: [backend README](../SystemCode/backend/README.md). Business state is above/step 4; uploads/queries/step-5 audio runner work; model pipeline was historically unimplemented.

Step 3 adds internal SQLite/files only, no routes/fields. Original bytes are files; meeting audio null until decode. Save public AudioRecord only afterward. CAS/history/file-recovery details: backend README.

## Step 4 implemented upload and common queries

POST/GET meetings and GET detail/status/transcript/summary/audio reuse 1.0.0 DTOs; no changes to 19 schemas/config/fixtures. Upload 202 only confirms original file/queued meeting registered in one SQL transaction. Step 5 launches dedicated audio runner; unprepared detail/audio 409. Extensions only prefilter; MIME never replaces step-5 validation. Retry/export below.

Upload boundaries, canonical query integers, errors, Range/resource closing: [backend README step 4](../SystemCode/backend/README.md). Exactly one file with filename; title/language at most once; no unknown fields. Missing title uses filename; explicit empty/whitespace title 422. Missing title with filename >200 requires explicit valid title. File content >200MiB returns 413. Metadata/headers/boundary/overhead errors 422, separate from content limit. Interrupted streams close spool; actual-byte cap applies without Content-Length.

## Step 5 audio preparation

Keep 19 schemas/config/fixtures; no new routes. After 202, processing/audio performs real decode/normalization. Success saves AudioRecord and internal processed pointer in one transaction; queued/vad awaits models, is_demo=false, audio_url still original. Failure failed/audio carries public unsupported_audio, duration_exceeded, or audio_decode_failed; status GET remains 200. Health audio reflects real decoder/runner ready/not_ready; processing_ready still false. M4A only self-contained normal zero-start AAC; complex/nonzero-start edits rejected. Full format/PTS/padding/sample rounding/ClipMap end tolerance: backend README step 5. Runner creates no transcript/summary/fake results.

List offset is additionally SQLite64-bit bounded. All queries must be unique/declared; unsupported historical revision returns 422. Missing meeting 404 meeting_not_found. Failed task without transcript: 422 processing_failed; failed summary 502, stale 409. Corrupt data/files 500 sanitized.

GET audio returns original with validated AudioRecord MIME. Single closed/open/suffix Range: 206; clamp oversized end; unsatisfiable/multiple ranges: 416 JSON with bytes */size. Content-Length is response byte count (JSON bytes for 416); Accept-Ranges: bytes on 200/206, Content-Range on 206/416. HEAD unimplemented 405. Original metadata headers cannot contaminate JSON errors; only valid 416 unsatisfied Content-Range conditionally survives. OpenAPI shows actual routes/Range metadata only.

## Step 7 internal processing boundaries

The 19 schemas/config/fixtures stay unchanged. Six internal service contracts/explicit mock CLI: [orchestration guide](../SystemCode/backend/meettrace_backend/pipeline/README.md). Private job records all service versions. WordTimeline/TranscriptResult publish in one transaction at the same target revision; stage predictions first save validated checkpoints. Summary failure preserves transcript. Internal/CLI retry runs only summary and CAS-checks current transcript/next historical summary revision. New transcript invalidates old summary, history queryable. Normal HTTP only prepared audio then; health model state unchanged; only explicitly new demo meetings create clearly mock content. No HTTP retry/export routes at that historical stage; retry follows below.

## HTTP summary retry

`POST /meetings/{meeting_id}/summary/retry` registered; reuses SummaryRetryRequest/AcceptedResponse; 19 schemas/config/fixtures unchanged. Requires `application/json`, actual content <=1024 bytes, strict validation (`"1"`, `1.0`, `true`, 0, unknown fields/query all 422 invalid_request).

Request synchronously claims internal summary-only job; conflicts immediate. Success 202 has summary/processing state; background thread runs summary, never repeats speech models. Missing meeting 404; no transcript/service 409 result_not_ready; noncurrent revision/already running/completed summary 409 version_conflict. Every HTTP request uses a new internal request key; failed/shutdown-cancelled attempts do not block later retry. Shutdown cooperatively cancels/awaits background work; cancelled status retryable.

Normal `run.py` connects no summary service; retries 409 result_not_ready; health unchanged (summary not_implemented, processing_ready=false). `run.py --demo-services` connects `mock-*` summaries only when DB/storage both differ from production defaults, and only handles demo-provenance meetings. C provides Services for real LLM integration.

## HTTP export

`GET /meetings/{meeting_id}/export` and `GET /meetings/{meeting_id}/exports/{export_id}` registered. Selection reuses ExportRequest/ExportResult; full ExportDocument validates internally. Downloads add internal content projection; 19 schemas/config/fixtures unchanged; no DB migration.

- Selection: only `format` (json/txt), required `transcript_revision`, optional `summary_revision`, each once. Versions are canonical positive decimal integers (`01`, `1.0`, empty, `null`, etc. => 422 invalid_request). Transcript must be current; supplied summary must be current/completed. Missing transcript or absent/failed summary: 409 result_not_ready. Noncurrent transcript/stale or mismatched summary: 409 version_conflict. Omit summary_revision for transcript-only.
- Immutable downloads: new `export_id` has content-layout prefix, e.g. `readable-v1-json-t2-s1`, `readable-v1-txt-t2`, preventing old cache reuse. Old `json-t2-s1`, `txt-t2` retain original layouts. History is append-only; same URL bytes unchanged; no generated/stored export files. Unpaired summary/transcript (validate_export failure), missing versions, or malformed IDs: 404 meeting_not_found.
- New content: UTF-8 TXT contains speaker utterances and three summary sections. JSON: `{transcript: [{speaker, text}], summary: {key_points: [text], decisions: [text], action_items: [{text, owner?, due_date?}]} }`; `summary` null without selection. Adjacent known-same-speaker segments merge; unknown speakers remain separate Unknown speaker entries. No times/audio metadata/IDs/revisions/schema/model/quality/flags/source references. Preserve summary's actual owner/deadline values. Demo explicitly says MOCK DATA at TXT top or JSON `notice`; real documents omit notice. Filename `meettrace-readable.txt/json`.
- Website always includes current completed summary; no Include summary option. Without one, clearly says transcript only. If an old running backend returns old-layout URL, UI asks for restart and refuses download to avoid presenting full metadata as concise output.
- Old-link compatibility: unprefixed JSON is full ExportDocument; old TXT retains title/meeting ID/duration/version/model/times/segment_id/flags/sources; original filename unchanged. Online transcript/summary queries unaffected; playback/source review still use full data.
