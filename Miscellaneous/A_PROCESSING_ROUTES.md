# A processing routes and runtime handover

Updated: 2026-10-28. Usage and integration instructions, not an experiment report or final report.

Current supplement: the frozen whole-audio ASR/global CTC route can explicitly connect to local HTTP through `SystemCode/backend/run.py --model-services`, using real TCN VAD and B speaker/word-level merging. Ordinary startup still only prepares audio, without configured summaries. Limited real GPU functional acceptance on this machine covered full ES2011a (1113.845375 seconds), 60-second speech, 2-second silence, export/Range, active/queued cancellation and shutdown/restart recovery after saving an ASR checkpoint. Full-meeting recognition words and alignment words exactly matched the frozen whole-audio control. Recovery published only revision1, with no active queue/worker or lease afterward; detailed receipts remain local. Real summaries separately passed functional checks on multiple short samples. These do not establish quality benchmarks, full-meeting summary quality or cross-platform acceptance. A's local turn/segment candidate code, route and validation boundaries remain unchanged; the 2026-10-25 candidate record below is historical.

## Current default and local candidate

| Route | Entry and behavior | Output/boundary |
| --- | --- | --- |
| Released default/control | `SystemCode/models/inference/run.py`: ASR over whole audio with 30-second outer windows, followed by Robust-Libri global CTC | Recognition, WordTimeline and diagnostics; CLI does not automatically call B/C, database or summaries |
| Explicit HTTP model Pipeline | `SystemCode/backend/run.py --model-services`: `vad → asr → alignment → speaker → transcript` | B uses WordTimeline for word attribution/merging; persistent queue/terminable workers; without summaries, preserves transcripts and reports partial_success |
| A local turn/segment candidate | `SystemCode/backend/run_turns.py`: predicted speech/speakers drive crops; A directly builds existing TranscriptResult | Writes only to ignored Dataset; no WordTimeline, B word merge or DB/current_results writes |
| Ordinary HTTP | Real decoding/normalization after upload | Stops at `queued/vad`, `processing_ready=false` |

**Candidate code exists only in A's existing local implementation workspace/local branch `codex/a-turn-segment-adapter`; no remote implementation branch exists.** Candidate Python implementation and dedicated tests are outside this release. Ordinary GitHub clones do not contain `run_turns.py`, the `turns` Python implementation or `test_a_turn_adapter.py`, so candidate commands cannot run directly. The [turns README](../SystemCode/backend/meettrace_backend/turns/README.md) hands over a local implementation without claiming its runtime code is published.

Both A routes use the same Whisper medium full/update 252 and frozen v5 bounded decoding controls, with weight SHA256 `e0596a7b6a1f4271eb4faf40032faf31e5e80407a3ed39a1986096176352b6e4`. The whole-audio CLI/HTTP default now uses `Dataset/bundles/medium-hf-v1`; see the [inference guide](../SystemCode/models/inference/README.md) for pinned public sources and automatic acquisition rules. Old bundles remain for their historical versions; source compatibility checks must not be bypassed. The old v2 bundle in candidate commands below matches its original local implementation/execution source; it does not mean the candidate was connected to HTTP or reaccepted here. The candidate did not change the default model or B/C interfaces; old small materials remain historical. See the [inference README](../SystemCode/models/inference/README.md) for default environment/bundle instructions.

## Invocation and asset prerequisites

Prepare the frozen inference environment, a medium deployment bundle matching the execution source, and compliant **16 kHz mono PCM16 WAV**. The standalone CLI does not replace upload audio preparation. Selected medium/Robust weights and complete bundles are not acquired with Git. A may share a verified bundle separately; recipients must still validate/preflight it. `export` requires A's locally selected weights and training/selection provenance files; it cannot create a model bundle from nothing in an ordinary clone. The current whole-audio default entry runs in a workspace with corresponding local assets; HTTP additionally needs selected B/C assets/dependencies. See the [backend guide](../SystemCode/backend/README.md):

```powershell
.venv/Scripts/python.exe -B SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe -B SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-hf-v1 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001-control
.venv/Scripts/python.exe -B SystemCode/backend/run.py --model-services
```

**The following commands apply only at the repository root of A's existing local implementation workspace (local branch `codex/a-turn-segment-adapter`, with no remote implementation branch):**

```powershell
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py preflight --bundle Dataset/bundles/medium-default-v2
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py infer --bundle Dataset/bundles/medium-default-v2 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --revision 1 --output Dataset/runs/turns/user-meeting-001-r1
```

Candidate CPU preflight first checks C's selected NPZ, B's five pretrained files and fine-tuned weights, then the same medium v2 bundle. In A's acceptance environment, preflight explicitly listed seven missing assets before CUDA: C `Dataset/checkpoints/vad/cnn-v2/runtime.npz`, B's five pretrained files and `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`. Obtain them from their owners and verify against respective locks; no automatic download or mock/reference-VAD fallback. CPU preflight does not establish GPU success.

Real infer runs CPU VAD → GPU B speaker → release B embedder → one Whisper runtime for all clips, with a shared lease during GPU stages; Robust is not called by default. Relative paths anchor to the repository root; output must use a new directory in ignored Dataset. Default deadline: 1800 seconds. Cancellation/failure cleans owned resources; loading, hashing and CUDA kernels support cooperative checks only, without hard interruption.

## Times, text and existing interfaces

Planning uses the original audio sample domain. The first version has zero padding; explicitly identical speakers merge only across safe silence of at most 0.2 seconds; clips are at most 30 seconds. Preserve short responses, unknown attribution and conflicting overlap, without recovering separate clean overlap tracks.

Text comes unchanged from selected v5 results, without deduplication, word-time interpolation or combining primary timing with fallback text. Version prefix: `a-turn-coarse-v1-`. `aligned` means coarse turn/crop localization, not exact grammatical sentence boundaries or successful word-level acoustic CTC. Every coarse segment has `needs_review=true`; evidence records `timing_source`, `granularity`, core/crop samples and model/policy provenance. unresolved preserves original text with both public times null; empty ASR appears only in sidecars because public Segment rejects empty text.

Public schema 1.0.0 and TranscriptResult shape are unchanged, but local files do not automatically enter the DB or web interface. Existing UI may display coarse-time review as generic “Check speaker”; the old stage list was not rewired either. Review reasons extend beyond speakers.

## Summaries, recovery and remaining integration

Candidate CLI disables summaries. Generic `TurnAdapter` calls summaries only with explicitly injected C service, declared service `version` and `provenance['summary']` identity; `RealAdapter` reads that identity from service `turn_provenance`. Both separately validate `summary_revision`. C's existing needs_review safeguard clears action-item owners when citing these coarse segments; no paid summary quality measurement was performed.

Checkpoints bind execution source, audio, model, predictions and policy; `--resume` can resume only the same unfinished run. Successful runs cannot be overwritten/resumed. Input, policy or model changes require a new run and transcript revision. Only final `run-summary.json` proves success. Local recovery does not replace original Pipeline database recovery; see the [turns README](../SystemCode/backend/meettrace_backend/turns/README.md) for locks/failure details.

B speaker/word-level merging and C VAD/summary standalone modules are delivered; C's delivery merged into main through `8f83e22`. The whole-audio route now has local HTTP assembly and the limited functional acceptance above. Candidate HTTP integration, coarse-time UI semantics and LLM remain outside this delivery. Neither standalone CLI includes a web lifecycle.

## Validation scope and untested items

The following local QA existed at the 2026-10-25 candidate handover and was not expanded by this whole-audio HTTP acceptance; it does not cover the unreleased candidate's real B/C chain:

- Full local regression: 763 passed, two platform skips, including the initial 12 A cases; expanded A-specific tests: 14 passed. These overlap and cannot be added to claim 765 full-suite tests.
- 400 standalone synthetic interval cases checked coverage/attribution for 3,246,080 speech samples; this does not establish real prediction correctness.
- Two fixed real-audio 30-second GPU decoder-only cases exactly matched archived primary/trace/control, and verified single load/close and lease cleanup. No real VAD/B chain ran; this does not establish WER improvement.

Historical candidate evidence stays in ignored `Dataset/local-research/a-turn-segment-v1`; raw results, screenshots, research scripts and large tables are not published. That environment lacked the seven B/C assets above, so the candidate's real B/C chain, new WER/DER, timing quality and paid summaries were untested. CI for that historical documentation PR does not cover the unpublished candidate. Local receipts for this limited whole-audio HTTP acceptance are stored separately from candidate records and do not count as candidate acceptance.
