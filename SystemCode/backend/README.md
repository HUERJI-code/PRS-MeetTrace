# Shared backend: audio preparation, explicit model processing and persistence

## Model download progress

Start with `--model-services` to enable speech processing. If the selected local A bundle is missing, the background runner downloads its pinned Whisper medium and alignment assets. `GET /api/v1/model-status` reports startup progress without triggering a download or loading models. It is separate from the unchanged health 1.2.0 response and frozen inference contracts.

The response contains `state`, `downloaded_bytes` and nullable `total_bytes`. States are `disabled`, `preparing`, `downloading`, `verifying`, `loading`, `ready` and `failed`. The byte count measures bytes read from the download responses; the total comes from the selected assets plus the pinned manifest. Reaching the byte total starts verification, not readiness. `ready` is published only after bundle validation and the runtime probe succeed. Existing local bundles are verified offline with no download total. Failures expose a generic state, keeping provider errors, credentials and local paths private.

The frontend shows a progress bar with downloaded/total size and percentage during download, then verification/loading messages. Recordings wait in the queue until processing is ready. The display polls once per second during startup; request failures retry after three seconds. Polling stops at `ready`, `disabled` or `failed`, and when the component unmounts. After resolving a setup failure and restarting the backend, reload the page. This is startup telemetry; use health and meeting status for current processing availability.

Only A's published bundle is acquired here. B's speaker assets and C's runtime dependencies must still be installed as documented. Restart the backend after updating this code so the new endpoint becomes available.


## Current HTTP integration boundaries, 2026-10-28

Ordinary `run.py` still only prepares real audio, stopping at `queued/vad` on success without importing/loading models. Explicit model mode assembles frozen medium/v5 whole-audio ASR + Robust global CTC, C's real TCN VAD and B's ECAPA speaker/word-level merge in one FastAPI app. It does not select the local turn/segment candidate or change models, thresholds, clustering parameters or accuracy.

Limited local real-GPU/HTTP functional acceptance passed on 2026-10-28: 60-second speech, 2-second silence and full ES2011a (1113.845375 seconds); JSON/TXT export 200, original-audio Range206, unconfigured summary retry 409, and correct completion of active-ASR/queued cancellation. The full meeting was stopped at alignment after saving its ASR checkpoint; restart reused the identical checkpoint and published only transcript revision 1. No active queue/worker or GPU lease remained. Full-meeting Recognition/aligned words exactly matched the frozen whole-audio control. Detailed receipts remain local. Real summaries separately passed multiple short-sample functional checks; these do not establish a new quality benchmark, full-meeting summary quality or cross-platform acceptance.

HealthResponse and OpenAPI collection version are **1.2.0**; existing results/configuration remain **1.0.0**. Strict boolean `processing_ready` indicates database, audio and transcription worker readiness, without promising summaries. `capabilities.summary` is separate: `not_ready` in model mode without a summary service (still `not_implemented` with models disabled by default), and HTTP summary retry returns `409 result_not_ready`. Successful transcription saves queryable/exportable results with `partial_success/summary`, `summary_status=failed` and null current summary. Silence never fabricates an empty summary without a configured service.

SQLite's persistent queue claims model tasks, with at most one active model worker per database. Tokens, PIDs and process creation identities prevent duplicate processing/PID reuse. Model execution holds no DB write transaction. Children own stage checkpoint/complete transcript bundle publication. Shutdown terminates/waits for children before releasing queue ownership. Shutdown tasks without published transcripts recover verified stages under the original request key; published transcripts never gain revisions through full reruns. Hard timeout/user cancellation are terminal; failures never automatically retry.

`POST /api/v1/meetings/{meeting_id}/cancel` cancels queued/running model tasks, including summaries, and explicit real summary retry.
`202 AcceptedResponse` means registration only; keep querying status. Cancellation becomes terminal only after confirmed worker exit.
Published transcripts remain readable/exportable, with summary cancellation reported as `partial_success/summary`, `summary_status=failed`.
Terminal tasks or no currently cancellable model/real summary retry return `409`; missing meetings return `404`. See the [public contract](../../Miscellaneous/API_CONTRACT.md).

Failures retain processing_failed/summary_failed. `error.details.reason` distinguishes processing_cancelled, processing_timeout, processing_interrupted, summary_interrupted, summary_failed and summary_not_configured without extending 1.0.0 enums. Unconfigured summaries use summary_not_configured. Default deployment bundle is now `Dataset/bundles/medium-hf-v1`, re-exported from the same selected assets without changing ASR weights/v5/CTC algorithms. The old bundle remains untouched. Execution-source compatibility fingerprints/derived alignment versions update with this integration; old bundles cannot bypass the check.

Model mode uses A's bundle, repository-included `SystemCode/models/vad/candidates/tcn.npz` and B's speaker snapshot/fine-tuned weights. Ordinary backend requirements exclude optional model dependencies. In a separate venv, install official CUDA 12.8 wheels first, then complete dependencies (including torchaudio/SpeechBrain):

```powershell
python -m pip install torch==2.10.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements-models.txt
python -m pip check
```

Python baseline is 3.11; the existing local model environment is 3.12. Pinned platform wheels/usable CUDA:0 are required. B's fine-tuned weights are in this private repository's GitHub Release `speaker-ecapa-ft-v6e16`, requiring repository access. Also download five files from the pinned public HF snapshot; see [speaker installation](../models/speaker/README.md#models-and-acquisition) for paths/sources/SHA checks. C's TCN weights come with the clone without separate application/download.

New users need not run `export`. When A's bundle directory is absent, explicit model mode downloads about 4.3 GB in the background from a pinned public Hugging Face commit, verifies allowlists/byte counts/SHA and publishes atomically. Valid existing bundles take offline priority; invalid ones fail without replacement. Ordinary startup/health never download. Prepare B assets as above without training/candidate switches. Initially run `python SystemCode/backend/run.py --model-services` and await preparation; health remains not_ready until all checks pass and processing_ready=true. See the [inference guide](../models/inference/README.md) for pins/failures; restart after code updates. A's bundle is [publicly released](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium) at revision `d287824cdc743418f36a47d96e4025202950f644`, pinned in `SystemCode/config/inference-release.json`. Remote files, anonymous complete cold download and subsequent offline reuse were verified. Short-audio real-GPU ASR+CTC passed with unchanged model/policy hashes; this does not establish accuracy gains. Obtain a code version containing automatic download/pinned release configuration; older checkouts may not support them. Existing bundle offline checks/startup:

```powershell
.venv/Scripts/python.exe SystemCode/models/inference/run.py validate --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/backend/run.py --model-services
```

`MEETTRACE_MODEL_SERVICES=true` also explicitly enables models. `--demo-services` cannot combine with model mode. `MEETTRACE_MODEL_TIMEOUT_SECONDS` defaults to 1800 seconds, must be finite/positive and at most 21600. Parent hard timeout includes worker initialization, GPU lease waiting and inference. `MEETTRACE_MODEL_BUNDLE_PATH`, `MEETTRACE_VAD_MODEL_PATH` and `MEETTRACE_SPEAKER_REPOSITORY` select local assets; relative paths resolve from repository root. `MEETTRACE_GPU_LEASE_DIRECTORY` must be shared/absolute. Asset relocation never changes frozen validation identity.

The explicit model thread first prepares missing A bundles in the background (`preparing_model_bundle`), performs lightweight metadata checks, then full asset/CPU tensor validation, TCN construction and CUDA dependency probing in a bounded child. Only success yields processing_ready=true. Probes do not prove all inputs fit CTC/GPU-memory budgets; first actual loading still strictly validates. Failed probes preserve base HTTP with model not_ready/no task execution; fix assets/environment and restart. Busy GPU leases consume the same deadline without competing loads. Standalone CLI/cross-deployment calls must use the same shared directory.

Complete attributable worker leases are cleaned after process exit using PID/creation identity, token and file identity. Hard termination may interrupt lease writing. Empty/truncated/unattributable locks are never automatically deleted: model capability becomes not_ready and evidence remains for operators to verify no active owner across deployments before targeted cleanup/restart. This service never seizes normal external CLI locks.

## Explicit real summaries independent of speech models

`--summary-services` or `MEETTRACE_SUMMARY_SERVICES=true` explicitly enables C's real grounded summaries.
Alone, it serves existing real transcripts through `POST /api/v1/meetings/{meeting_id}/summary/retry`, without loading VAD/ASR/CTC/speaker.
Only combined `--model-services --summary-services` continues new uploads through real summaries. Both default to disabled and cannot mix with `--demo-services`.
Retry bodies still require exact current `transcript_revision`; unconfigured/not-ready, conflicts and duplicate active requests return 409.

Set `MEETTRACE_SUMMARY_ENDPOINT`/`MEETTRACE_SUMMARY_MODEL` explicitly and inject `MEETTRACE_SUMMARY_API_KEY` through a trusted server environment/secure session.
Never put keys in files, CLI arguments, DB, frontend or logs; `.env` is not read automatically.
Initial OpenAI example (code has no endpoint/model defaults):

```powershell
$env:MEETTRACE_SUMMARY_ENDPOINT='https://api.openai.com/v1/chat/completions'
$env:MEETTRACE_SUMMARY_MODEL='gpt-6-luna'
$env:MEETTRACE_SUMMARY_REASONING_EFFORT='none'
$env:MEETTRACE_SUMMARY_ATTEMPTS='1'
.venv/Scripts/python.exe SystemCode/backend/run.py --summary-services
```

`reasoning_effort` is sent/enters version identity only when explicit; default omission retains C's original provider request/identity.
Default budgets: 120 seconds, 2 attempts/chunk, 2500 total generated tokens/attempt, 12000 UTF-8 bytes/chunk, 32 chunks.
See the [summary guide](meettrace_backend/summary/README.md#explicit-http-assembly-and-budgets) for configurable limits/`budget_manifest()`.
2500 includes reasoning; 120 seconds/at most 64 default requests are engineering limits, not cost guarantees. Retries may duplicate charges.

`capabilities.summary=ready` means only local configuration/credentials/independent worker availability, **not provider connectivity or summary quality acceptance**; startup makes no external requests.
Full/retry calls in one DB share the `summary_calls` gate. Waiting consumes summary deadlines; full tasks also obey remaining model-job deadlines.
Summary workers support cancellation/hard termination, publishing failures/releasing ownership only after confirmed exit. Transcripts publish atomically first and survive summary failure/cancellation/shutdown/crash.
Billable calls never replay automatically; a new explicit retry is required. Restart performs passive recovery even without summaries/models enabled: only after confirming old owner/child exit does it converge interrupted summaries to `partial_success/summary`, `summary_status=failed`. Standalone retries use `summary_interrupted`; full model worker summary-stage crashes use `processing_interrupted`; previously requested cancellation uses `processing_cancelled`.
Confirmed dead call owners are cleaned. Passive recovery creates no tasks, loads no models and sends no provider requests.
Limited real summary requests used credentials injected through the user's PyCharm environment; agents never read/record credential values.
A 105.2-second sample used one chunk, one attempt, 2500 tokens and 120 seconds to return 5 fully referenced key points. Two minor semantic strengthenings remain; this does not establish all-conclusion semantic acceptance/full-meeting/benchmark quality.

Additional handoff checks on 2026-10-28: a fresh clone/new venv on the same Windows/Python 3.12 machine passed dependency installation, anonymous A public bundle/B public pretrained snapshot acquisition, authorized B private Release fine-tuned weight acquisition (repository access required; C TCN included), 67.84-second speech/2-second silence, export, original-audio Range206 and persistent queries after restart. Same-machine isolated installation is not cross-platform acceptance. The user's original backend separately completed real `gpt-6-luna` / reasoning `none` summaries for 1113.845375-second ES2011a, transcript revision 1/summary revision 1, all 19 reference IDs/versions legal. Human review still found minor modality/scope strengthening, one locally incomplete citation, broad evidence and verbosity. Comprehensive semantic quality is not established. Functional checks do not replace quantitative evaluation; DER remains unaccepted because the original scorer is unavailable.

This section is current; Steps 3–9 and “models/summaries not connected” below retain historical boundaries.

A/B/C standalone model services are delivered; ordinary HTTP still stops at queued/vad. A's unpublished local turn/segment candidate only writes Dataset in its existing local workspace without DB/HTTP. See [processing routes, prerequisites and validation limits](../../Miscellaneous/A_PROCESSING_ROUTES.md).

Step 5 adds real audio preparation atop base services below. Steps 3/4 describe storage/HTTP boundaries, not implemented inference.

One `create_app()` FastAPI factory implements health, OpenAPI/docs, startup configuration validation, public errors, request IDs and logs. Actual routes include health/docs/OpenAPI, upload/list/detail/status/transcript/summary queries and conditional original-audio reading. SQLite/file/version storage, real decoding/normalization and a dedicated runner are integrated. Step 7 adds explicit internal pipeline/service contracts, standalone summary retry/mock CLI; HTTP summary retry/JSON/TXT export are registered. Real models remain outside ordinary HTTP lifecycle. Normal uploads never return mock success.

## Installation and startup

Supported Windows/Linux platforms require pinned av/numpy binary wheels. CI/project baseline is Python **3.11**; check other Python/architecture wheel compatibility rather than assuming any 3.11+ works. From repository root create a project environment without global installation:

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py
```

On Linux activate `.venv/bin/activate`, then use the same install/start commands. Default binding is only `127.0.0.1:8000`; `--port 8001` changes local port, without external-binding options. Ctrl+C stops.

- Health: `http://127.0.0.1:8000/api/v1/health`
- Swagger UI: `http://127.0.0.1:8000/docs`
- Actual OpenAPI: `http://127.0.0.1:8000/openapi.json`

Health returns `backend=ready`, `processing_ready=false`; DB is ready only with usable connection/schema. Audio is ready when decoder libraries/process identity/active runner are usable, otherwise not_ready; vad/asr/speaker/summary are not_implemented. This means base services are alive, not meeting processing. UI assets use FastAPI's default CDN; `/openapi.json`/health need no external network.

## Configuration and logging

Default [project configuration](../config/project.example.json) resolves from source independently of caller cwd. Entry scripts accept absolute invocation from other directories. Optional variables: [redacted example](.env.example); `.env` is not loaded automatically.

```powershell
$env:MEETTRACE_CONFIG_PATH='SystemCode/config/project.example.json'
$env:MEETTRACE_LOG_LEVEL='INFO'
python SystemCode/backend/run.py
```

Relative config paths resolve from repository root; absolute paths work. Log levels accept only DEBUG/INFO/WARNING/ERROR, default INFO. Empty paths/invalid levels, missing/unreadable files, invalid JSON/public fields reject startup with reason categories only, without values/paths/secrets/stacks. No failure fallback exists; after public config passes, lifespan initializes DB/files.

Every HTTP response carries `X-Request-ID`. A single incoming 1–64-character value beginning alphanumeric and continuing alphanumeric/underscore/hyphen is retained; missing/duplicate/invalid values generate `req_`+32 random hexadecimal digits. Error body request_id matches header. IDs correlate logs, not authentication/idempotency.

Each app has a separate logger without root-logger modification. JSON logs contain method, matched route template, status, duration, request_id. Unknown routes use `<unmatched>` to avoid path/query credentials. Logs exclude body/authorization/full headers/raw exceptions/stacks. Startup disables Uvicorn access logs (which contain queries), filtering exception logs to safe messages. Other ASGI hosts must also disable raw-URL access logs; supported startup uses commands here.

Unified ErrorResponse handles 422 validation, HTTP exceptions (404/405 included) and unexpected 500s without echoing ValidationError input/body/ctx or HTTPException.detail. Case-insensitive allowlisting preserves Allow, WWW-Authenticate, Proxy-Authenticate, Retry-After, Accept-Patch, Accept-Post, Cache-Control, Vary; other headers are dropped. Old entity metadata (Content-Type/Length/Encoding/Range, ETag/Last-Modified, etc.) and Transfer-Encoding/Trailer framing never transfer to new JSON errors. JSONResponse determines type/byte length; boundaries generate/override X-Request-ID. Unimplemented routes return 404 invalid_request rather than claiming meeting retrieval. HTTP codes retain true semantics.

Unexpected exceptions return 500 only before response start. Starlette reraises after 500; outer boundaries prevent raw server stack logs. Started streams/background failures cannot retract statuses; log request_failed and propagate safe exceptions without pretending completion. This is not processing/task queue implementation.

## B/C integration and validation

Use `from meettrace_backend import create_app` for the same app and `app.include_router(router)` for later routes, never a second app. Valid config is `app.state.public_config`; request IDs are `request.state.request_id`. Probe/error routes exist only in tests. Repository/files/audio runner use lifespan; model/summary services/resources follow later modules.

Public DTOs use `meettrace_contracts`; summaries call `validate_summary`, exports `validate_export`. DTO/config remain 1.0.0; new HealthResponse separately uses 1.1.0/OpenAPI info.version=1.1.0. See [contract](../../Miscellaneous/API_CONTRACT.md) for structural/Python cross-object checks.

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests -q
# Set PYTHONPATH=SystemCode/backend in the current shell before regeneration.
python -m meettrace_contracts.schema
python -m meettrace_contracts.examples
```

Tests retain 83 Step 1 checks and add HTTP/config/logging/correlation IDs, 1.0.0 hash regression/real cross-cwd uvicorn smoke tests. Tests use only 127.0.0.1, stop children on exit, download no audio/models and call no paid APIs. CI pins runtime/TestClient and forbids zero tests. Windows sandboxes blocking asyncio socketpair require local network execution permission; set TEMP/TMP to your writable location if needed.

## Step 3: SQLite and file storage

Startup lifespan now opens standard-library sqlite3, runs ordered migrations and opens internal Repository/FileStore; shutdown closes connections. create_app itself validates configuration paths without creating resources. ASGI lifespan must run for database capability. Database health is ready after actual schema/FK checks, not_ready if damaged/closed; Step 5 checks audio. VAD/ASR/speaker/summary remain not_implemented and processing_ready=false. Storage changes neither 1.0.0 DTO/configuration nor 1.1.0 health structure.

Default locations (repository-relative and Git-ignored):

```text
Dataset/runtime/meettrace.sqlite3
Dataset/runtime/meetings/.owner
Dataset/runtime/meetings/{meeting_id}/original/{server_uuid}.bin
Dataset/runtime/meetings/{meeting_id}/processed/{server_uuid}.bin
Dataset/runtime/meetings/{meeting_id}/exports/{server_uuid}.bin
```

Set MEETTRACE_DATABASE_PATH/MEETTRACE_STORAGE_PATH as needed; relative paths always resolve from repository root. The DB cannot be inside meetings root; existing symlinks/Windows junctions/reparse points in paths are rejected. Empty/invalid paths, unknown/future DB versions, nonempty unversioned databases, incomplete/falsely versioned changed DDL and root ownership conflicts fail safely without resets. Runtime directories require exclusive service management. Malicious local replacement of directories/links is outside the permission boundary; original user filenames never become actual paths. Database/storage roots are mutually bound. Relocation/backup recovery requires offline migration and ownership rechecking; changing only one path cannot bypass checks.

Internal entry points are app.state.repository and app.state.files (lifespan only); B/C need no separate SQLite connections. Repository supports create_meeting/get_meeting/list_meetings, save_audio, save_status/get_status and save_result/get_result. FileStore supports save_file/get_file/open_file/reconcile. Step 4 connects upload/common queries to these methods; Step 5 audio/later modules use internal services.

```python
import io
meeting_id, status = app.state.files.create_uploaded("Meeting", "client-original.wav", io.BytesIO(valid_wav_bytes))
# Atomically register a real original file and queued meeting; the audio runner prepares it.
status = app.state.repository.get_status(meeting_id)
# Wait for runner status.stage == 'vad'; then read the saved immutable audio:
# audio = app.state.repository.get_meeting(meeting_id)['audio']
# Later model modules save_result(...); do not call save_audio again.
# Version writes require the exact current transcript AND summary revision, or None.
app.state.repository.save_result("transcript", transcript,
    expected_transcript=None, expected_summary=None)
```

Raw meetings contain ID/title/original filename/timezone-aware ISO8601 created_at/ProcessingStatus. Before decoding, audio=None without fabricated duration, sample rate or AudioRecord. Pagination sorts created_at descending then binary meeting_id ascending. IDs use public validation and reject Windows device names/case-insensitive duplicates. File DB records store only file_id, meeting_id, kind, relative path, size and SHA256, not audio BLOBs.

Each meeting has one immutable original file; processed/exports allow multiple UUID artifacts. Server-generated names identify all real temporary/final files; original_filename is metadata only. save_file reads at most 64 KiB at once, defaults/caps at 200 MiB and rejects empty/oversized files; callers may lower max_bytes. It exclusively creates a temporary file, flushes/fsyncs, publishes through a same-filesystem hard link (required; unsupported filesystems fail explicitly), then registers the DB record without replace-overwrite. Reads check path ownership, size/hash and reject cross-meeting access/damaged metadata.

Current SQLite schema version=3 (Step 5 v2 adds audio_jobs/normalized_audio; Step 7 v3 adds pipeline/demo/checkpoint, preserving v1/v2 data), marked by PRAGMA user_version. Individual execute migrations/version updates share one transaction without implicitly committing executescript. Foreign keys/unique constraints, BEGIN IMMEDIATE writes and 10-second busy timeout serialize initialization/version writes; read transactions preserve snapshots. Basis: [Python sqlite3 transaction docs](https://docs.python.org/3.11/library/sqlite3.html), [SQLite transactions](https://www.sqlite.org/lang_transaction.html). Lock timeout may fail writes without silent overwrite/infinite waiting.

Result types are transcript/summary/vad/words/speaker, with public-Pydantic-validated JSON TEXT payloads. Save/read check meeting IDs and original duration. AudioRecord additionally checks title, original_filename, original byte count and server-derived audio_url. Transcript revisions strictly increase without overwrite; new transcript/current pointer/status save together. Old summaries remain in history while current clears and summary_status=stale. Summary revisions increase monotonically across history, bind the current transcript and validate references. get_result(revision) reads history; current queries reject stale summaries. save_status also requires current-version CAS; summary failure preserves transcripts. Repository contains no automatic model processing/retry/orchestration; Step 5 runner handles audio preparation.

Files and SQLite are **not one transaction**. File writes/publication/DB registration/reconcile share a SQLite write lock so recovery never deletes another connection's active file. Ordinary exceptions roll back DB and clean only temporary/new files created by that attempt; UUID collisions never delete existing files. Crashes may leave .part or published unregistered .bin files. Startup/explicit reconcile require verified root ownership and the DB write lock, removing only unregistered .part/UUID.bin in the server namespace and retaining unknown filenames. Missing/damaged registered files reject startup/read without deleting DB records. Stop all instances, restore matching file/DB backups and check hashes. Hardware power-loss durability, network filesystems and external malicious concurrent directory modification are outside first-version guarantees; cross-system atomicity is not claimed.

Tests add restart/real-byte hashes/no BLOBs, migration rollback/concurrency, version CAS/history, invalid references/JSON, pagination ties, file failures/collisions/recovery, isolation/path links, lifespan and real CLI startup failure redaction. Real symlink tests skip without Windows permission but run in Linux CI; existing 18 model schema hashes remain. All DB/small files are temporary; existing real run.py smoke tests explicitly override DB/storage, never writing default Dataset.

## Step 4: real upload and query HTTP

POST/GET `/api/v1/meetings` and GET `/{meeting_id}`, `/status`, `/transcript`, `/summary`, `/audio` are implemented. See below for summary retry/export. Step 5 audio runner is implemented; real model pipeline/LLM remain outside the ordinary HTTP lifecycle. Upload 202 means original file/meeting are registered queued in the same SQL transaction, followed by asynchronous preparation. health.processing_ready=false; model capabilities remain not_implemented.

```bash
curl -F "file=@small-meeting.wav" -F "language=en" -F "title=Meeting demo" http://127.0.0.1:8000/api/v1/meetings
curl "http://127.0.0.1:8000/api/v1/meetings?offset=0&limit=20"
curl http://127.0.0.1:8000/api/v1/meetings/RETURNED_ID/status
```

Multipart requires exactly one file with filename, plus only title/language, each at most once. language defaults to en and supports only en; title defaults to original filename, with explicit empty/whitespace rejected as 422. filename must be nonempty, at most 255 characters and contain no controls. Without title, filenames over 200 characters return 422; C must submit a valid explicit title without silent truncation. Original filenames are metadata only. Case-insensitive WAV/FLAC/MP3/M4A extensions are prefiltered; declared MIME does not prove format, with actual bytes/channels/duration validated by Step 5.

Actual received file content is capped at 200 MiB, returning 413 upload_too_large without trusting Content-Length and supporting chunked/no-length input. Ordinary multipart overhead is excluded from file size. Independent caps: 32 KiB cumulative nonfile overhead, 4 KiB per text field, 8 KiB/16 headers per part, 1–70 ASCII boundary characters and 512 Content-Type characters. Invalid structure/duplicates/unknown fields, empty files, header/text/overhead overflow and malformed/truncated boundaries return 422 invalid_request; unsupported extensions return 415 unsupported_audio. The closing boundary must be recognized. Disconnect closes all temporary spools but cannot guarantee clients receive a response. Internal tests inject smaller caps through private factory parameters; no HTTP/environment override changes production limits.

The bounded parser reads at most 64 KiB fragments, counts actual file bytes in callbacks before spooling and never accepts arbitrarily large disk writes before rejection. Memory spool defaults to 1 MiB; remaining data uses temporary disk within file caps. Parsing/validation failure, cancellation and completion all close spools. Temporary/final copies may coexist, requiring sufficient temporary/storage space for legal 200 MiB uploads. Blocking SQLite/filesystem/hash work runs in threadpools, not 200 MiB event-loop copies. Ordinary failures roll back meeting/file registration and clean only current files/empty directories. SQLite/filesystem crashes retain Step 3 recovery without complete atomicity claims.

Queries accept only declared parameters. offset/limit use canonical decimal integers (0 or positive integers without leading zeros; no signs/spaces), offset up to signed SQLite 64-bit maximum and limit 1–100. Duplicate/unknown queries return 422. Detail/status/result/audio accept no query parameters; historical revision returns 422. Path IDs use public checks and reject device names. Missing IDs return 404 meeting_not_found; unregistered routes still return base 404 invalid_request. One read snapshot/bulk joins produce list total/order/item processing without mixed concurrent versions; detail validates through MeetingDetail.

Before decoding, detail/audio return 409 result_not_ready and status remains 200 queued. Without current transcript, transcript returns 409, or 422 processing_failed for failed tasks. Summary not generated returns 409, failure 502 summary_failed, stale 409 version_conflict. Summary failure leaves transcripts readable. Existing/silent results come from internally stored DTOs; HTTP never automatically creates/returns mocks. Damaged DB/files return 500 internal_error with redacted messages/logs and no storage paths.

Original audio is readable only after validated AudioRecord storage, returning original bytes. MIME follows actual AudioRecord.format (audio/wav, audio/flac, audio/mpeg, audio/mp4). Before headers, each response checks ownership, size and SHA256, returning 500 on failure. No Range returns 200; single bytes=start-end/start-/-suffix returns 206 with correct Content-Length, Accept-Ranges: bytes and Content-Range. Oversized end clamps to the last byte; oversized suffix returns the whole file as 206. Multiple ranges/headers, invalid or unsatisfiable ranges return 416 public JSON with Content-Range: bytes */size. JSONResponse sets JSON type/length without old encoding/framing. Range never resets audio timing. GET only; HEAD returns 405. FDs close in ASGI lifecycle finally, including errors before headers, during transmission and cancellation.

OpenAPI declares actual multipart, public errors and audio Range/response headers; all 19 public schemas/configuration/mock examples remain unchanged. Tests cover real multipart/ASGI receive early termination/closure, success/failure rollback, multiple meetings/version states, bytes/MIME/Range, corruption, logs and actual run.py upload→status/list→shutdown→same-DB restart queries. Tests use tmp small files without default Dataset writes or leftover services.

## Step 5: real audio preparation

Pinned runtime dependencies are PyAV **18.1.0** and NumPy **2.3.4**. PyAV platform wheels bundle FFmpeg libraries, without system ffmpeg/ffprobe or startup software/model downloads. See [PyAV v18.1.0 installation](https://github.com/PyAV-Org/PyAV/blob/v18.1.0/docs/overview/installation.rst). Supported platforms are Windows/Linux with Python 3.11 as validation baseline; other Python/architectures require pinned-version wheels. Unavailable process identity/libraries or unsupported platforms yield audio=not_ready with queued meetings, never fabricated success. vad/asr/speaker/summary remain not_implemented and processing_ready=false.

Inputs pass real magic/structure checks, use restricted demuxers with external protocols disabled and open the verified original file handle. Support is limited to one audio stream without video/other streams, 1/2 channels and 8–96 kHz. WAV supports RIFF/RIFX PCM u8/s16/s24/s32 (not RF64/floating WAV); FLAC is FLAC; MP3 is non-free-format Layer III; M4A is self-contained AAC. M4A external dref, leading empty edits, multiple edits, non-1x edits or nonzero presentation starts exceeding one input sample return unsupported_audio. **Not all edited AAC containers are guaranteed compatible**. HLS/concat/URLs/fake-WAV playlists are rejected before decoding. Extensions/MIME only prefilter uploads; AudioRecord.format uses actual detection.

Full decoding checks damaged frames/packets, actual stream parameters and total duration rather than trusting container duration. Available WAV/FLAC sample counts must match decoded counts; unknown FLAC duration uses all actual frames. Normal MP3 priming maps to playback time 0. AAC tail padding is trimmed only when decoded packet ends match declared presentation counts and the tail difference is at most 1024 source samples; short duration headers alone cannot truncate bad media. Valid internal PTS gaps preserve equivalent zeros rather than concatenating frames. Overlaps exceeding one sample/unsupported edits are rejected. The 3600-second limit covers the full original presentation timeline including gaps, without trimming leading/internal silence.

Output is fixed 16 kHz mono PCM16 WAV. Stereo converts to float, averages channels arithmetically, then resamples without gain, denoising or silence trimming. Original duration=original timeline samples/source rate. Target count is floor(n*16000/sr+0.5), at least one. Resampling filter tail zero-extension only obtains boundary samples without extending original time. Internal `PreparedAudio` cross-checks counts/duration; `ClipMap` adds crop offsets only. Quantized endpoints allow at most one standard sample and clamp to original duration, never scaling the whole axis. `app.state.audio_runner.normalized(id)` returns internal file metadata/PreparedAudio, rechecking original AudioRecord, processed ownership, hashes and real WAV headers/counts. Writable paths never enter public HTTP DTOs.

After POST 202 the dedicated runner advances to processing/audio. Success atomically registers AudioRecord, processed file, normalized pointer and queued/vad, awaiting later VAD. audio_url still reads immutable original bytes, is_demo=false. Failures save failed/audio with unsupported_audio, duration_exceeded or audio_decode_failed; status GET remains 200 without retroactively changing 202. No fabricated transcript/summary or automatic failure retry; full later orchestration is separate.

Ordered SQLite schema v2 migration adds audio_jobs/normalized_audio while retaining v1 meeting/file/result history. At most one audio attempt per DB uses short claim/publication transactions; full decoding holds no DB write lock. Token/PID/process creation stamps identify ownership; expired leases cannot preempt live owners. Linux zombies count as dead; restart recovers dead owners. Publication additionally checks token/stage/old results to prevent later-stage overwrite. Only meetings with original DB registration and eligible upload/audio queue states are claimed. Internal raw meetings await file registration; registered but missing/damaged files fail. Prefer atomic create_uploaded above, never constructing paths from original filenames.

Children are limited to 120 seconds, 512 MiB memory and 115200044 output bytes (maximum PCM16 data +44-byte WAV header). Linux additionally limits CPU to 125 seconds and terminates on parent death. WindowsJob covers both venv launcher/real Python and terminates on owner closure. Input remains capped at 200 MiB; actual decoding/output are bounded and original/work/final copies require enough local disk. Work path `.audio_work/{attempt_token}/normalized.wav` belongs to that attempt; failures clean only its artifacts. Shutdown cancels children and waits for closed handles, returning unfinished attempts to queued/audio. Restart recovers old queues without republishing prepared audio. Startup recovery holds SQLite's write lock, preserves live-owner work directories and cleans only standard temporary content confirmed ownerless, retaining unknown content for review. File/SQLite publication retains Step 3 recovery without cross-system atomicity claims.

Tests generate small WAV/FLAC/MP3/M4A without downloads. Offline checks cover four real formats with mono/stereo/leading silence, pulse positions, AAC padding, sample rates/mean downmix, truncation/stream limits, child failures, independent DB claims, migration rollback and default cross-cwd run.py upload/restart normalized reuse. Linux CI cannot skip for missing codecs. All 19 public schemas/configuration/examples remain unchanged.

## Step 7: internal orchestration and explicit mocks

The [complete integration and execution guide](meettrace_backend/pipeline/README.md) defines six strict stage contracts, original-seconds timing, complete internal versions/checkpoints, short-transaction owner/CAS fencing, complete transcript bundle publication and summary-only retry. Explicit mock CLI defaults to isolated Dataset/demo DB/storage with new synthetic audio, registers demo provenance before real decoding and uses is_demo=true/mock-* versions/text. Normal HTTP uploads remain is_demo=false/queued/vad without model lifespan runners, health.processing_ready=false. All 19 public schemas/configuration/examples remain unchanged. HTTP summary/retry/export had not yet been added at this step; retry follows below. Steps 3–6 above retain historical boundaries; Step 7 describes current internal pipeline capability.

## HTTP summary retry

`POST /api/v1/meetings/{meeting_id}/summary/retry` uses `summary_retry.SummaryRetries`: `Pipeline.claim_summary` validates/claims synchronously in the request; `Pipeline.finish_summary` runs in a non-daemon background thread. CLI `retry_summary` remains their synchronous composition. Lifespan shutdown cooperatively cancels/waits for summary threads before closing audio runner/DB. See the final section of the [API contract](../../Miscellaneous/API_CONTRACT.md) for errors/limits.

Ordinary startup has no summary service and returns 409 result_not_ready. Explicitly enable mock summary integration locally with separate nondefault DB/storage:

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
python SystemCode/backend/run.py --port 8000 --demo-services
```

`create_app(summary_services=...)` is the real-summary injection point; mock Services handle only demo-provenance meetings.

## HTTP export

`GET /api/v1/meetings/{meeting_id}/export` validates current transcript (and current completed summary) and returns `ExportResult`; `download_url` targets `/exports/{export_id}`. Converters live in `meettrace_backend/exports/` (C owns export content; A's routes map parameters/errors only): `select_export` selects versions, `load_export` reads historical versions and `validate_export` checks pairing before rendering JSON `ExportDocument` or UTF-8 text. New links identify content layout through `readable-v1-`, followed by format/result versions. TXT/JSON contain speaker speech and the complete selected summary without times, IDs, sources, models or version metadata; demos still clearly state MOCK DATA. Old unprefixed links retain original rendering/historical bytes. Online results/internal ExportDocument validation remain complete, all 19 public schemas/configuration/examples unchanged; only the download route's internal OpenAPI describes new content. History is append-only, links immutable, and no export files/migration are needed. See the final [API contract](../../Miscellaneous/API_CONTRACT.md) section for complete parameters, errors and text content.
