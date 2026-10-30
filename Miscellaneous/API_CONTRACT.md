# MeetTrace public API contract

All business paths below use `/api/v1`. JSON uses UTF-8, `snake_case` and strict public models. Existing result/configuration contracts remain **1.0.0**; HealthResponse and OpenAPI `info.version` are **1.2.0**. Per-meeting result revisions are independent of schema versions.

Authoritative definitions: [meettrace_contracts](../SystemCode/backend/meettrace_contracts/__init__.py), generated [JSON Schema](../SystemCode/config/contracts.schema.json) and [synthetic fixtures](../SystemCode/config/contract.examples.json). Unknown fields, numeric strings and nonfinite numbers are rejected. JSON Schema alone cannot check cross-object references: use `validate_summary`/`validate_export` or result-containing `MeetingDetail`. Contract validation does not establish semantic accuracy.

## Startup and readiness

Ordinary startup prepares audio then stops at `queued/vad`. Explicit `--model-services` connects TCN VAD → frozen medium/v5 full-audio ASR → Robust global CTC → ECAPA speaker/transcript merging. Separate `--summary-services` enables real GPT summaries, including summary-only retry without speech models. See [backend setup](../SystemCode/backend/README.md).

| Route | Response |
| --- | --- |
| GET /health | 200 HealthResponse; capabilities database/audio/vad/asr/speaker/summary; each ready/not_ready/not_implemented |
| GET /model-status | Startup object: `state`, nonnegative integer `downloaded_bytes`, positive integer or null `total_bytes` |
| GET /docs | Swagger UI, outside `/api/v1` |
| GET /openapi.json | Actual OpenAPI, outside `/api/v1` |

`processing_ready` is strictly boolean and requires database/audio/transcription-worker readiness; summary capability is independent. Summary readiness checks local configuration/worker availability, without a provider request or quality guarantee. Health 200 means the HTTP service is alive.

Model startup states: `disabled`, `preparing`, `downloading`, `verifying`, `loading`, `ready`, `failed`. Download bytes count received A-bundle data; total is selected assets plus manifest, null when no download is scheduled/needed. Only runtime-probe success means ready. Polling does not trigger downloads or loads. Responses expose no paths/credentials/provider exceptions; reload clients after server restart.

## Objects and timing

| Object | Key constraints |
| --- | --- |
| AudioRecord | Decoded original metadata, upload bytes/duration/rate/channels, internal rate/channels, original audio_url and is_demo; absent from upload 202 |
| SpeechIntervals | Original duration/model version; sorted non-overlapping intervals; silence empty |
| WordTimeline | ASR/alignment versions, transcript revision; unique word_id; known times sorted by start |
| SpeakerTimeline | Unique meeting-local speaker_id/label; overlapping/unknown attribution allowed |
| TranscriptResult | Revision/language/model version, speakers and unique segment_id; multiword turns allowed |
| SummaryResult | Explicit transcript/summary revisions, model version, completed status; key_points/decisions/action_items with globally unique item_id and nonempty distinct references |
| ProcessingStatus | Stage/status/summary_status/revisions; nullable progress/error; unknown progress stays null |
| ExportResult | Selected transcript/optional summary revision, json/txt format, same-origin download_url |
| ErrorResponse | code/message, nullable string-key/value details, request_id; no secrets/internal paths/stacks |

Times are seconds on the original recording, using `[start_sec, end_sec)` within duration. Word/segment `aligned` requires paired valid times; `failed` requires both times null. Keep text/order and review notices; never substitute zero or invent playback anchors. Overlapping transcripts are allowed, sorted by known start.

Speaker labels are meeting-local, never automatic real identities. Unknown speaker_id is null; uncertain/unknown/overlap/failed-alignment attribution requires `needs_review=true`. Unknown action owner/due_date is null; deadlines preserve supported wording. Summary references must exist in the selected current transcript; playback times come from transcript queries, not summary fields.

A new transcript revision invalidates the current summary (`stale`, null current summary/revision), preserving history. Summary retry increments summary_revision against an explicit transcript_revision. Segment IDs are stable within a revision, not guaranteed across revisions. Strict consumers must not silently accept changed fields/enums/defaults; update models/schema/fixtures/callers together.

## States and failures

Status: `queued`, `processing`, `completed`, `partial_success`, `failed`. Stage: `upload`, `audio`, `vad`, `asr`, `alignment`, `speaker`, `transcript`, `summary`, `done`. Summary status: `not_started`, `queued`, `processing`, `completed`, `failed`, `stale`.

Queued/processing may lack results and have null error. Completed requires done and current transcript/summary revisions. Silence has empty versioned speech/transcript arrays and, with configured successful summaries, empty summary arrays. No summary service means `partial_success/summary`, `summary_status=failed`, current summary/revision null, with saved transcript available. Summary failure never deletes transcripts.

Model failures retain `processing_failed`; summary failures retain `summary_failed`. `error.details.reason` distinguishes `processing_cancelled`, `processing_timeout`, `processing_interrupted`, `summary_interrupted`, `summary_failed`, `summary_not_configured`. Cancellation is terminal only after worker exit. Published transcripts survive; cancellation/timeouts never automatically retry. Restart may recover verified unpublished transcription checkpoints, but never automatically replays billable summaries or creates extra transcript revisions after publication.

## Meeting routes

| Method/path | Request | Success | Main errors |
| --- | --- | --- | --- |
| POST /meetings | multipart: exactly one file; optional title/language=en | 202 AcceptedResponse with meeting_id, queued processing, status_url | 413 upload_too_large; 415 unsupported_audio; 422 invalid_request |
| GET /meetings | offset=0, limit=20 (1–100) | 200 MeetingListResponse; newest creation first, then meeting_id ascending | 422 invalid_request |
| GET /meetings/{meeting_id} | Path ID | 200 MeetingDetail; audio/processing/nullable transcript/summary | 404 meeting_not_found; 409 result_not_ready before decode |
| GET /meetings/{meeting_id}/status | Path ID | 200 ProcessingStatus, including failed jobs | 404 meeting_not_found |
| GET /meetings/{meeting_id}/audio | Optional single byte Range | 200 original bytes / 206 range | 404 meeting_not_found; 409 result_not_ready; 416 range_not_satisfiable |
| GET /meetings/{meeting_id}/transcript | Current only | 200 TranscriptResult, including empty silence | 404 meeting_not_found; 409 result_not_ready; 422 processing_failed without readable transcript |
| GET /meetings/{meeting_id}/summary | Current only | 200 SummaryResult | 404 meeting_not_found; 409 result_not_ready/version_conflict; 502 summary_failed |
| POST /meetings/{meeting_id}/summary/retry | JSON, required transcript_revision | 202 AcceptedResponse; summary-only work | 404 meeting_not_found; 409 result_not_ready/version_conflict; 422 invalid_request |
| POST /meetings/{meeting_id}/cancel | No query | 202 AcceptedResponse: cancellation registered; keep polling | 404 meeting_not_found; 409 result_not_ready/version_conflict when terminal/no cancellable work; 422 invalid_request |
| GET /meetings/{meeting_id}/export | format=json/txt; required transcript_revision; optional summary_revision | 200 ExportResult | 404 meeting_not_found; 409 result_not_ready/version_conflict; 422 invalid_request |
| GET /meetings/{meeting_id}/exports/{export_id} | Immutable URL returned by selection | 200 UTF-8 JSON/TXT attachment | 404 meeting_not_found for missing meeting/export/versions or invalid pairing |

Upload 202 confirms registration, not decoding/inference completion. Only WAV/FLAC/MP3/self-contained normal zero-start AAC M4A, 1–2 channels, 8–96 kHz, at most 200 MiB content/3600 seconds are supported. Actual decode is authoritative; complex AAC edits, external references and damaged files fail. Asynchronous errors `unsupported_audio`, `duration_exceeded`, `audio_decode_failed` appear in failed/audio status without changing the original 202.

Multipart permits no unknown/duplicate fields. Title defaults to filename; explicit blank title fails. Filename is nonempty, control-free, at most 255 characters; filename over 200 characters needs an explicit valid title. Limits excluding file bytes: 32 KiB cumulative overhead, 4 KiB/text field, 8 KiB/16 headers per part, 1–70 ASCII boundary characters, 512 Content-Type characters. Malformed/truncated/empty input or overflow returns 422; actual file bytes are counted without trusting Content-Length.

Queries permit only declared parameters, each once. Integer text is canonical unsigned decimal (no leading zeros/signs/spaces); offset is SQLite signed-64-bit bounded. Historical revision queries on current result routes are rejected. Retry requires application/json, at most 1024 actual body bytes and strict positive integer transcript_revision. Missing service/transcript returns 409 result_not_ready; changed revision or running/completed summary returns 409 version_conflict. Explicit failed/stale retry creates no duplicate meeting and never reruns speech models.

Original-audio MIME follows validated format: audio/wav, audio/flac, audio/mpeg, audio/mp4. Single closed/open/suffix byte ranges return 206 with Accept-Ranges/Content-Length/Content-Range; oversized end clamps. Invalid/multiple/unsatisfiable ranges return 416 JSON with `Content-Range: bytes */size`. Range never resets timing. HEAD is unimplemented (405).

Export revisions cannot default. Transcript must be current; selected summary must be current/completed and paired. Omit summary_revision for transcript-only. New `readable-v1-` URLs return speaker utterances plus selected summary content, without timing/IDs/sources/models/versions; unknown speakers remain Unknown speaker. JSON has transcript speaker/text entries and nullable summary with key_points/decisions/action_items; TXT has equivalent sections. Demo downloads explicitly mark MOCK DATA. Old unprefixed URLs retain full ExportDocument/original TXT layouts. History is append-only and URL bytes immutable; online query results retain all review/reference metadata.

Every response carries X-Request-ID: retain one valid 1–64-character incoming value starting alphanumeric and continuing alphanumeric/underscore/hyphen; otherwise generate `req_` plus 32 hexadecimal digits. Error body request_id matches. Unified errors sanitize validation input/details and exceptions; unexpected faults are 500 internal_error. Unknown routes/405 use invalid_request; 405 retains Allow. Error conversion drops stale entity/framing headers; only allowlisted semantic headers and valid unsatisfied Content-Range survive. Streams already started cannot retract status. No authentication/idempotency guarantee is implied by request IDs.
