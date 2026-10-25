# A opt-in turn/segment adapter

This local adapter is an alternative A input/timing policy, not an HTTP integration
or a replacement for B's word merge. The selected full fine-tuned medium/update252
and frozen v5 decoder remain unchanged. No training, references, experiments,
downloads, paid summaries, database/current-result writes, or HTTP readiness changes
are performed here. Initial planner heuristics are frozen engineering choices;
there is no measured accuracy improvement claim.

**Publication boundary:** this is documentation only. The Python adapter,
`SystemCode/backend/run_turns.py`, and tests remain unpublished in A’s existing
local implementation workspace/local branch `codex/a-turn-segment-adapter`; no
remote implementation branch exists. A normal clone cannot run these commands.
See the [route and validation guide](../../../../Miscellaneous/A_PROCESSING_ROUTES.md).

Only from that existing A local implementation workspace repository root, with
an already prepared 16 kHz mono PCM16 WAV:

```powershell
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py preflight
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py infer --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --revision 1 --output Dataset/runs/turns/user-meeting-001-r1
```

Preflight verifies all selected C runtime and B snapshot/fine-tuned asset hashes,
then the `medium-default-v2` bundle with the existing CPU preflight. Missing assets
are listed before CUDA and never replaced with mocks. Currently the selected C/B
assets must be provisioned locally before real inference is possible. CPU preflight
does not certify CUDA execution. Infer needs the frozen inference runtime environment
and CUDA:0. `--bundle`, `--deadline`, and `--lease-dir` follow the independent inference
entry point conventions; the default deadline is 1800 seconds. Relative paths anchor
the repository root. Outputs must be below ignored Dataset.

The unchanged whole-audio/word-CTC control remains available:

```powershell
.venv/Scripts/python.exe -B SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-default-v2 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001-control
```

## Callable ownership

`TurnAdapter(vad, speaker, decoder, provenance=..., summary=None)` accepts existing
unchanged VAD and SpeakerService protocols. It returns `Result.transcript` (the
existing public TranscriptResult), an evidence dictionary, and an optional summary.
Pass a Recording, positive revision, existing bounded Context, and optional
`LocalStore`. Injected services and decoder resources are borrowed and never closed
by A. The decoder is a context-manager factory accepting Context; it yields a
callable `(pcm16_bytes, absolute_start_sample, context)` returning existing
`decode.window` evidence. It must manage one runtime for all clips and identify
its frozen model/decoder in caller provenance. `mode` explicitly distinguishes
`real-model-predictions`, `synthetic-fixture`, or
`saved-model-prediction-component`; saved predictions are component experiments,
not a true end-to-end run. No default fake service exists.

Summary injection requires a declared service `version` and an explicit
`provenance['summary']` identity containing provider/config/version without secrets.
For RealAdapter the summary service must expose this as `turn_provenance`.
The callable optional `summary_revision=` can differ from the transcript revision;
omitting it requests the same integer as the transcript revision for the initial
local summary. Both the returned summary revision and service version are checked.

`MediumClipDecoder(bundle, lease_dir=...)` is the reusable A-only acoustic context
for explicit decoder-only checks when B/C assets are unavailable. It yields the
same `(pcm, original_start_sample, context)` callable, loads one runtime, and records
`environment` with strict loading, peaks, and post-close memory. Default behavior
acquires the existing shared lease. Its explicit `caller_holds_lease=True` option
is only for an assembly already inside that deployment lease; it never acquires a
second lease. Decoder-only checks are component checks, not full B/C integration.

`RealAdapter(repository, bundle, lease_dir=..., summary=None)` owns its selected
services and runtime. It checks audio before expensive operations, runs C on CPU,
then holds one existing shared GPU lease across B and ASR. It drops its B embedder
and collects references before loading a single WhisperRuntime, which is closed
on success, exception, and cancellation. Empty predicted VAD skips speaker, ASR,
and lease acquisition. Real preflight still requires the selected assets. Summary
is disabled unless a caller explicitly injects C's service; current-transcript
citations are validated with the unchanged public checker.

## Timing and text semantics

All source boundaries quantize once to original 16k sample indices. Planner
intersects complete VAD speech with speaker evidence, retaining short replies,
uncovered unknown regions, uncertainty, and overlaps. Conflicting active spans
become reviewed unknown ownership; no overlap tracks or confidence are invented.
Adjacent safe same-speaker regions may merge across at most 0.2 seconds of silence
when there is no competing/unknown/review speaker evidence. Complete short regions
and pauses are preferred; uninterrupted long regions split deterministically into
at most 30 seconds. Caps limit source intervals, planner work, and clips, rejecting
excess input rather than discarding speech. Subsample intervals that collapse on
the original sample grid are rejected explicitly.

Policy v1 has **zero context padding**. Every crop equals its planned core; long
splits never include neighboring voiced context. Context optimization is deferred
because selected fallback text may have no usable segment timestamps. Text comes
literally from `control.text` (the v5 selected candidate), never primary text/time,
punctuation splitting, word interpolation, deduplication, or deletion. Each nonblank
selected output produces one public segment. Empty output remains an explicit
reviewed utterance in the sidecar because public Segment disallows blank text.

The public `model_version` starts `a-turn-coarse-v1-` and binds policy plus new A
sources. In this version **aligned means localized coarse turn/crop**, not word
acoustic alignment. `evidence.json` repeats this distinction and records absolute
core/crop samples, PCM hashes, selected text, raw decoder evidence, policy and model
provenance. Unresolved selected output preserves text with failed/null public times
and review flags. Every coarse segment is marked `needs_review=True` with sidecar
reason `coarse_turn_timing`, preserving C's existing cautious owner-null behavior.
No WordTimeline is fabricated and B's word merge is never called.
Local JSON outputs are not written to DB/current_results and do not automatically
appear in the UI. The existing renderer may label coarse timing review as generic
“Check speaker”; its old stage list is not rewired. Docs-only PR CI checks published
legacy code/docs, not this unpublished local implementation or its tests.
Known coarse speaker attribution still depends on upstream predictions and can be
wrong; review/overlap flags remain visible to the existing renderer.

## Local recovery and limitations

`binding.json` binds recording hash/sample count/path, revision, model/source
provenance, and policy. `plan.json` binds VAD/speaker predictions and cores.
Per-clip checkpoint identity and payload hashes must match on explicit `--resume`;
audio is rechecked before completion. Policy, model, audio, or source changes need
a new run and transcript revision; the local adapter cannot police revisions in
an unrelated external database. IDs are deterministic within a revision and core
plan. Production callers must make service/provenance identity truthful.

An exclusive per-run lock rejects simultaneous writers; stale locks are never
automatically stolen. Successful runs cannot be resumed or overwritten.
`transcript.json` and `evidence.json` are saved before optional summary, so a failed
summary can be retried with the same binding/clip cache. A prior `failure.json` is
attempt history; only the final atomically published `run-summary.json` certifies
success and lists output hashes. Cancellation/failure exits nonzero and releases
owned resources; cooperative kernel/load/hash boundaries are not hard interrupts.
Output limits are 64MiB per JSON and 256MiB total. No DB/HTTP wiring, lexical
context recovery, streaming, word timing, or actual accuracy evaluation is claimed.
