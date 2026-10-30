# Processing orchestration and explicit mock integration

The pipeline defines six service interfaces, short transactions, checkpoints, versioned transcript publication and summary-only retry. The [backend](../../README.md) connects it to real TCN VAD, medium/v5 ASR, Robust-Libri alignment, ECAPA/clustering, transcript merging and configured summaries. Ordinary startup without model services stops after audio preparation.

The synchronous pipeline uses a 120-second cooperative default; HTTP workers apply their configured parent-enforced deadline, cancellation and shutdown. Input/service identities bind checkpoints, and owners/current-revision checks prevent stale writes. A published transcript survives later summary failure. `Services.summary=None` produces `partial_success/summary`; retry without a summary service returns 409.

## Explicit mock execution

Run from the repository root (the script also accepts absolute invocation from any cwd; relative DB/storage paths always resolve from the repository root):

```powershell
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario success
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario silence
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario processing-failure
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario summary-failure
```

Each call creates a new two-second original synthetic WAV using the same real decoder/normalizer. Mock speech content is not recognized from the waveform; output is fixed at `[MOCK] Synthetic demonstration.`. Defaults are isolated in ignored `Dataset/demo/meettrace.sqlite3` and `Dataset/demo/meetings`; production default DB/storage paths are rejected. Explicit `--database` and `--storage` can select another isolated pair; both precede the subcommand.

Meeting, original file and `synthetic-pcm-demo-v1` provenance are registered in one transaction, committed before any audio runner claims them. Initial AudioRecord publication sets `is_demo=true` from meeting provenance and remains immutable. Mock services accept only meetings with that provenance and demo flag, using `mock-*` versions throughout. Ordinary HTTP uploads lack demo provenance even in this database, remain `is_demo=false` after preparation and cannot use these mock services.

Query mock records using the existing single backend, without a second app:

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
.venv/Scripts/python.exe SystemCode/backend/run.py --port 8000
```

CLI JSON gives meeting_id and ProcessingStatus. Existing `/api/v1/meetings`, detail, status, transcript, summary and audio/Range endpoints can query them. processing-failure deliberately fails at ASR with a safe public error and no fabricated transcript; summary-failure preserves the transcript with `partial_success/summary`, `summary_failed` and no current summary. Silence calls only VAD, creating empty intervals/words/speakers/segments and summary, without ASR/alignment/speaker/merge/summary service calls.

Retry only the summary of a failed record:

```powershell
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py retry-summary RETURNED_ID --transcript-revision 1 --request-key retry-1
```

This calls only summary, checks the exact current transcript_revision and next historical summary_revision, and is idempotent for the same key after success without repeating inference. Run while the backend is active, or stop it, retry and restart to query. Stale transcripts, changed inputs/configuration, summaries updated by other requests and new retries for already successful summaries conflict. After failure, reuse the key with identical configuration or explicitly choose new summary configuration with a new key. HTTP `/summary/retry` reuses `claim_summary` (synchronous within the request) and `finish_summary` (background), with a new key per request; see HTTP summary retry in the [backend guide](../../README.md).

## B/C adapter interfaces

See the six Protocols and strict DTOs in [contracts.py](contracts.py). A provides `Pipeline(repository, audio_runner, services)`; B/C implement service functions and construct `Services`, without another FastAPI app or SQLite access.

| Stage | Input | Return type | Owner |
| --- | --- | --- | --- |
| vad | Recording, Context | SpeechIntervals | C |
| asr | Recording, predicted SpeechIntervals, Context | Recognition (no fabricated word timing) | A |
| alignment | Recording, predicted SpeechIntervals, Recognition, target transcript_revision, Context | WordTimeline | A |
| speaker | Recording, predicted SpeechIntervals, Context | SpeakerTimeline | B |
| transcript | Recording, WordTimeline, SpeakerTimeline, target transcript_revision, Context | TranscriptResult | B |
| summary | TranscriptResult, target summary_revision, Context | SummaryResult | C |

`Recording` contains only recording identity, a 16k mono PCM16 path verified by hash/real WAV header/sample count, duration and original-seconds timeline, with offset=0. Arguments contain no Repository, AMI references, true speaker count or physical speaker ID. Original channels/titles/human labels are not prediction hints. Cropping adapters must use existing ClipMap offsets to return original seconds, never whole-axis scaling. Services must not modify input files. In-process objects are copied at call boundaries so mutation of previous-stage objects cannot bypass validation.

Construction example (each callable follows the table signature; actual implementations belong to later tasks):

```python
from meettrace_backend.pipeline import Pipeline, Services, Versions

services = Services(
    versions=Versions(vad='vad-config-v1', asr='asr-config-v1',
        alignment='alignment-config-v1', speaker='speaker-config-v1',
        transcript='merge-config-v1', summary='summary-config-v1'),
    vad=vad_service, asr=asr_service, alignment=alignment_service,
    speaker=speaker_service, transcript=transcript_service, summary=summary_service,
)
# Explicit owner code calls this only after actual adapters have been supplied:
status = Pipeline(repository, audio_runner, services).run(meeting_id, request_key='initial')
# New deliberate transcript generation uses a new key, such as 'revision-2'.
```

Each service calls `context.check()` at entry and in long loops; orchestration checks cancellation/deadline again after return. The default/maximum 120 seconds is a **cooperative deadline**: it cannot hard-interrupt arbitrary Python callbacks or limit model-process memory. Future real models needing hard timeout/resource limits require a terminable worker adapter; this step adds no dependencies/model worker. Existing audio decoder subprocesses retain their independent hard limits.

Every output undergoes public model validation again, plus exact meeting/duration/target revision/declared model_version checks (WordTimeline model_version=ASR version, alignment_version=alignment version). All six service versions stay in the internal job without extending the 19 public schemas. Recognition word_id is unique; alignment cannot change word identity, order or text. Merged segments must cover recognized words completely and in order, never splitting a word; speaker identities must come from SpeakerTimeline. Aligned segment boundaries must come from covered words. Segments containing failed words retain null times and needs_review; other segments may keep reliable timing. Merge may change whitespace, never recognition content. Summary additionally validates current version, historical sequence and source segment IDs; structural checks do not judge whether evidence semantically supports LLM conclusions.

## Transactions, recovery and limitations

SQLite schema3 adds demo_provenance, pipeline_jobs, pipeline_checkpoints and a unique active-meeting index through ordered migration, retaining v1/v2 meetings, files, audio pointers and result history. Migration failure rolls back the whole operation. Short transactions claim token/PID/process-creation stamps; independent connections cannot process one meeting twice concurrently. Service calls hold no DB write lock; expired leases do not preempt live processes. Recovery checks process creation identity and active same-process tokens; dead/exited owners can recover. There is no background model queue or automatic failure retry.

Each stage begins by writing ProcessingStatus; after validation it saves private checkpoints and job configuration/input hashes as persistent stage records. Structured `pipeline_stage` events go through the supplied AudioRunner logger, containing only generated job_id and fixed stage/outcome, without transcripts, versions, raw exceptions or paths. Explicit CLI defaults to a silent logger and emits result JSON only. Recovery uses only validated checkpoints with the same request key, normalized audio/metadata, service versions and matching current revisions, without rerunning them. Predictions obtained before stage failure remain checkpoints; words/speaker/transcript are not public current results without a complete bundle. Configuration changes require a new request key and never overwrite old checkpoints.

After merge, VAD/words/speaker/transcript, current pointers, transcription status and job target revision publish in one transaction. WordTimeline advances with transcript to prevent sequence drift if alignment succeeds but a later stage fails. New transcripts clear current summary while preserving summary history. The summary transaction again CAS-checks both current revisions and owner, preventing stale/inflight summaries from overwriting new transcripts. Owners losing CAS release only their own job without changing later meeting status; other processes can immediately claim new requests.

Once published, transcripts never rerun earlier full-request stages even after restart. Summary failure or cancellation at that point requires explicit retry-summary. Successful full requests with the same key return current state idempotently; only a new full key deliberately creates another transcript version. If another internal caller bypasses bundle publication and writes WordTimeline alone, causing words/transcript history mismatch, orchestration safely conflicts without forcibly overwriting history. All in-app model calls should use this orchestration write path.

Raw exceptions never enter public status/CLI; only safe categories and stages remain. Service failures never masquerade as completed. Files/SQLite retain FileStore's crash-recovery boundary. Malicious local programs concurrently rewriting managed directories are unsupported, and callbacks are not a security sandbox.

Tests cover real synthetic audio→cross-cwd CLI→existing run.py→HTTP/Range→stop→summary retry→restart query, ordinary-upload isolation, stage order/empty/failure, partial alignment/bad output/references, cancellation/transaction rollback, checkpoint restart, two-connection exclusion, concurrent stale summaries, version history and v2→3 migration/failure rollback.

Step 8 implemented the standalone ASR baseline and Recognition adapter; see SystemCode/models/asr/README.md. Earlier “models unimplemented” descriptions here refer to the full pipeline/lifecycle; ordinary HTTP and health readiness remain unchanged.

Step 9 provides standalone `meettrace_alignment.runtime.CtcAlignmentService` implementing `AlignmentService`; see the [alignment guide](../../../models/alignment/README.md). Add models/alignment, models/asr, backend and data to the import path; explicitly construct an offline Runtime, pass expected_asr_version and register service.version in Services.versions.alignment. Inputs are only original audio/Recognition; speech checks identity without cropping. Model version/target revision/word IDs/original text remain intact; failed timing is paired null. aligned means a candidate passing the frozen CTC heuristic, not human-verified timing. This service is not registered in the ordinary HTTP lifecycle and does not replace other mock services.
