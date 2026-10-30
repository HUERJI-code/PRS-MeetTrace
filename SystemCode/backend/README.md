# MeetTrace backend

The FastAPI backend stores uploads, prepares audio and exposes versioned meeting results. Ordinary startup stops at `queued/vad`. Explicit `--model-services` runs TCN VAD → fine-tuned Whisper medium/v5 → Robust global CTC → ECAPA speaker attribution and transcript merging. Add `--summary-services` for real grounded GPT summaries; the two switches are independent.

## Install and start

Run commands from the repository root. Python 3.11 is the project/CI baseline; the local model environment was verified with Python 3.12. Windows/Linux need binary wheels for the pinned dependencies.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py
```

On Linux activate `.venv/bin/activate`, then use the same install/start commands. Default binding is `127.0.0.1:8000`; use `--port 8001` to change the port. Ctrl+C stops the service.

- Health: `http://127.0.0.1:8000/api/v1/health`
- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI: `http://127.0.0.1:8000/openapi.json`

Health/OpenAPI use version **1.2.0**; existing result/configuration contracts remain **1.0.0**. `processing_ready` means database, audio and transcription-worker readiness. Summary readiness is reported separately in `capabilities.summary`. A healthy base server alone does not mean models are available.

## Real transcription

Install the CUDA wheels first, then the remaining model dependencies in the project environment:

```powershell
python -m pip install torch==2.10.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements-models.txt
python -m pip check
python SystemCode/backend/run.py --model-services
```

Full inference requires usable CUDA:0; there is no CPU acoustic-model fallback. Prepare [B's speaker assets](../models/speaker/README.md#models-and-acquisition): the fine-tuned weights require access to the private GitHub Release `speaker-ecapa-ft-v6e16`, plus five files from the pinned public Hugging Face snapshot. C's TCN asset `SystemCode/models/vad/candidates/tcn.npz` ships with the repository.

A's default bundle is `Dataset/bundles/medium-hf-v1`. When absent, explicit model startup downloads approximately 4.3 GB from the public repository/revision pinned in [inference-release.json](../config/inference-release.json), verifies byte counts/SHA-256 and publishes atomically. Valid existing bundles take offline priority; invalid/incomplete directories fail without replacement. Ordinary startup and health never download models. See the [inference guide](../models/inference/README.md) for identity, standalone commands and resource limits.

`GET /api/v1/model-status` reports startup `state`, `downloaded_bytes` and nullable `total_bytes`. States are `disabled`, `preparing`, `downloading`, `verifying`, `loading`, `ready`, `failed`. Download completion still requires verification and a successful runtime probe. This read-only endpoint exposes no local paths/provider errors. After fixing setup failures or updating code, restart the backend and reload the frontend.

| Setting | Meaning |
| --- | --- |
| `MEETTRACE_MODEL_SERVICES=true` | Alternative explicit model enablement |
| `MEETTRACE_MODEL_BUNDLE_PATH` | A bundle override |
| `MEETTRACE_VAD_MODEL_PATH` | TCN asset override |
| `MEETTRACE_SPEAKER_REPOSITORY` | B local asset override |
| `MEETTRACE_MODEL_TIMEOUT_SECONDS` | Finite positive deadline; default 1800, maximum 21600 seconds |
| `MEETTRACE_GPU_LEASE_DIRECTORY` | Shared absolute lease directory across deployments/CLI callers |

Asset paths resolve from repository root when relative. Relocation does not bypass frozen identity checks. Preparation/validation failures leave base HTTP available with models `not_ready`; fix the cause and restart. The deadline includes worker initialization, GPU lease waiting and inference. Unknown/truncated lease locks are retained for operator review; verify all deployments have no active owner before targeted cleanup.

## Real summaries

`--summary-services` or `MEETTRACE_SUMMARY_SERVICES=true` enables real summaries. Alone it serves existing transcripts through summary retry without loading speech models. Combine both switches to summarize new uploads:

```powershell
$env:MEETTRACE_SUMMARY_ENDPOINT='https://api.openai.com/v1/chat/completions'
$env:MEETTRACE_SUMMARY_MODEL='gpt-6-luna'
$env:MEETTRACE_SUMMARY_REASONING_EFFORT='none'
$env:MEETTRACE_SUMMARY_ATTEMPTS='1'
python SystemCode/backend/run.py --model-services --summary-services
```

Inject `MEETTRACE_SUMMARY_API_KEY` through the trusted server environment. Endpoint/model have no code defaults; `.env` is not automatically loaded. Never put real keys in command arguments, source files, frontend, database or logs. Reasoning effort is sent and included in version identity only when explicitly configured.

Default limits are 120 seconds, 2 attempts/chunk, 2500 total generated tokens/attempt, 12000 UTF-8 bytes/chunk and 32 chunks. Configure `MEETTRACE_SUMMARY_TIMEOUT_SECONDS`, `MEETTRACE_SUMMARY_ATTEMPTS`, `MEETTRACE_SUMMARY_MAX_COMPLETION_TOKENS`, `MEETTRACE_SUMMARY_CHUNK_BYTES`, `MEETTRACE_SUMMARY_MAX_CHUNKS`; see the [summary guide](meettrace_backend/summary/README.md#explicit-http-assembly-and-budgets). Retries may duplicate charges; token limits include reasoning.

Summary readiness checks local configuration/worker availability without provider requests; it does not establish connectivity or semantic quality. Full processing and retry share a database call gate. Waiting consumes deadlines. Transcripts publish first and survive summary failure/cancellation/crash. Billable calls never replay automatically; request a new explicit retry.

Without summary services, successful transcription (including silence) becomes `partial_success/summary`, `summary_status=failed`, with null current summary. Transcript/audio/export stay available; summary GET returns 502 and retry returns 409. No fabricated summary is substituted.

## Uploads, persistence and recovery

```bash
curl -F "file=@Dataset/raw/audio/ES2002a.Array1-01.sample.wav" -F "language=en" -F "title=Sample" http://127.0.0.1:8000/api/v1/meetings
curl "http://127.0.0.1:8000/api/v1/meetings?offset=0&limit=20"
curl http://127.0.0.1:8000/api/v1/meetings/RETURNED_ID/status
```

Upload 202 confirms file/meeting registration; query status for asynchronous processing. Uploads accept WAV/FLAC/MP3/self-contained AAC M4A, at most 200 MiB/3600 seconds, 1–2 channels and 8–96 kHz. Actual media is decoded with pinned PyAV/NumPy; no system FFmpeg command is required. Multiple streams, unsupported AAC edits/external references and damaged audio fail explicitly. Audio preparation produces 16 kHz mono PCM16 without trimming the original timeline; playback always uses the original upload. See the [API contract](../../Miscellaneous/API_CONTRACT.md) for request validation, routes, Range and result errors.

SQLite stores status and immutable result history; original/normalized audio are owned files with hashes. Short transactions protect claims and publication; decoding/model execution holds no DB write transaction. At most one model worker per database runs at a time. PID/creation identity and tokens fence ownership, and transcript bundles publish atomically at one revision.

`POST /api/v1/meetings/{meeting_id}/cancel` registers cancellation with 202; terminal status appears only after worker exit. Published transcripts remain readable. Terminal/no cancellable work returns 409, missing meetings 404. Cancellation/timeouts never automatically retry. Shutdown terminates and awaits workers before closing storage. Restart can reuse verified unpublished transcription checkpoints with matching input/service identity; published transcripts do not acquire extra revisions through full replay. Interrupted summaries converge to failure after confirmed owner exit without provider replay.

Failure codes remain `processing_failed`/`summary_failed`; `error.details.reason` distinguishes `processing_cancelled`, `processing_timeout`, `processing_interrupted`, `summary_interrupted`, `summary_failed`, `summary_not_configured`.

## Configuration and B/C integration

[project.example.json](../config/project.example.json) is the default public configuration. [Environment examples](.env.example) contain no credentials. Relative paths anchor to repository root, independent of working directory.

| Setting | Default/purpose |
| --- | --- |
| `MEETTRACE_CONFIG_PATH` | `SystemCode/config/project.example.json` |
| `MEETTRACE_LOG_LEVEL` | `INFO`; DEBUG/INFO/WARNING/ERROR only |
| `MEETTRACE_DATABASE_PATH` | `Dataset/runtime/meettrace.sqlite3` |
| `MEETTRACE_STORAGE_PATH` | `Dataset/runtime/meetings` |

Invalid configuration fails startup without fallback. DB/storage roots are mutually bound; DB cannot be inside the meetings root. Existing links/junctions, ownership conflicts and invalid schema versions fail safely without resets. Back up/relocate while offline and preserve both roots and ownership.

Use `from meettrace_backend import create_app` and the same FastAPI app. Lifespan owns `app.state.repository`, `app.state.files`, `app.state.audio_runner`; public configuration is `app.state.public_config`. Repository APIs include `create_meeting/get_meeting/list_meetings`, `save_status/get_status`, `save_result/get_result`; FileStore provides `save_file/get_file/open_file/reconcile`. Prefer `files.create_uploaded(...)` for atomic registration. Version writes require exact expected transcript/summary revisions. Do not create separate SQLite connections or reconstruct file paths from client filenames.

The [pipeline guide](meettrace_backend/pipeline/README.md) defines six service interfaces, versions, checkpoints and CAS publication. A's `Assembly.asr`/`.alignment` implement the shared interfaces; B supplies speaker/transcript merging and C supplies VAD/summary. `create_app(summary_services=...)` is the summary injection point. `--demo-services` is explicitly mock-only, requires both nondefault database/storage paths and handles only demo-provenance meetings; it cannot combine with real model/summary switches.

Every response has `X-Request-ID`; a single valid 1–64-character incoming ID is retained, otherwise one is generated. Public JSON errors are sanitized. Structured logs contain method, matched route template, status, duration and request ID, excluding bodies, credentials, raw URLs and exception stacks. Supported startup disables raw Uvicorn access logging; other ASGI hosts must do likewise. Errors after streaming starts cannot retract an already sent status.

New export URLs use `readable-v1-` and preserve immutable selected versions. TXT/JSON downloads contain speaker utterances and selected summary content; online result queries retain complete timestamps, references and review flags. Old unprefixed export URLs retain their original layouts.

## Verification

```powershell
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests
```

Offline tests use temporary storage. Real GPU/HTTP checks covered speech, silence, a full meeting, summaries, export/Range, cancellation and restart recovery. Measured model performance and evaluation scope are documented in the [final report](../../ProjectReport/PRS-Group7-MeetTrace-Final-Report.docx). Reproducing integrated DER still requires the original speaker scoring implementation; installation was checked on Windows.
