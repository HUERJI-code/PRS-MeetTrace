# C → A/B: VAD, summary and user workflow integration guide

The original Pipeline handover remains valid. A also has an unpublished local turn/segment candidate; its CLI disables summaries, while callable use calls C only through explicit injection. Coarse needs_review timing triggers the existing owner-null safeguard. See [processing routes, invocation prerequisites and validation boundaries](A_PROCESSING_ROUTES.md).

Updated: 2026-10-25. This guide explains how A/B connect C's completed modules and their remaining work.

## 1. Delivery status and code acquisition

C completed a standalone lightweight CNN VAD inference service, configurable summary service, source validation and long-transcript chunking, user guide and manual evaluation checklist. **The real full HTTP workflow is not connected and no summary provider has been selected; standalone module acceptance does not establish full-system acceptance.**

C's standalone modules merged into main through `8f83e22`. Historical commits inherited in order by the original delivery branch:

| Commit | Content |
| --- | --- |
| `84d493d` | VAD baseline and real candidate model inference |
| `781ba63` | Configurable summaries, source checks and offline tests |
| `ab215dc` | User guide and evaluation checklist |

A/B can synchronize main containing `8f83e22` to obtain these modules, without remerging historical branches or copying implementations. This merge excludes A's unpublished local turn/segment code and does not establish a connected full HTTP model workflow.

2026-10-25 update: original Tiny CNN inference weights are authorized for Git delivery; see the [weight guide](../SystemCode/models/vad/bundle/README.md). Experiment data, model weights, secrets and runtime results otherwise remain in ignored Dataset.

## 2. Overall calls

```text
A: upload → decode to standard audio → existing Pipeline
  C: VAD(Recording, Context) → SpeechIntervals
  A: ASR + alignment → Recognition / WordTimeline
  B: speaker(Recording, SpeechIntervals, Context) → SpeakerTimeline
  B: transcript merging → TranscriptResult
  C: summary(TranscriptResult, summary_revision, Context) → SummaryResult
A: existing orchestration persists results, versions and states
B: existing web queries, source playback, summary retry and export
```

This illustrates interface relationships; the existing Pipeline controls actual stage order and transactions. All modules share one backend and public DTOs. C services do not access the database or add separate HTTP services.

## 3. A: connect VAD

- Code: `SystemCode/models/vad/meettrace_vad/runtime.py`.
- Factory: `build_service(model_path)`; call: `vad(recording, context)`.
- Input: public Recording pointing to prepared **16 kHz, mono, PCM16 WAV**; no upload containers or manual labels.
- Output: public SpeechIntervals using original-recording seconds; no speech gives `intervals=[]`.
- Version: `vad-tinycnn-v2-e6-t0.15-zero-v1`; read/register `vad.version`.

The repository provides `SystemCode/models/vad/bundle/runtime.npz`; load directly or copy to `Dataset/checkpoints/vad/cnn-v2/runtime.npz`:

```text
SHA256: 20a3649c85e75b8a38c14fd041fe4c4e5c8b11c7aed209803040457b74c6e0a5
```

Configuration lock: `SystemCode/models/vad/model.lock.json`. Validate weights during initialization; missing/invalid weights must fail explicitly, without automatic mock or energy-baseline substitution. Runtime needs only existing NumPy and public contracts, without PyTorch/CUDA; reexporting requires additional PyTorch.

Add `SystemCode/models/vad` and `SystemCode/backend` to the import path. Load once during service initialization, using an absolute model path resolved from application configuration, without depending on the launch directory.

## 4. A: connect summaries and register versions

Code: `SystemCode/backend/meettrace_backend/summary/`. `build_from_env()` builds the summary service, with no default provider/model. Inject these server-side only; code does not automatically load `.env`:

| Environment variable | Content |
| --- | --- |
| `MEETTRACE_SUMMARY_ENDPOINT` | Complete HTTPS completion endpoint without credentials/query |
| `MEETTRACE_SUMMARY_MODEL` | Supported model name, preferably version-pinned |
| `MEETTRACE_SUMMARY_API_KEY` | Server-side key, excluded from frontend, logs and Git |

Provider selection remains pending; do not enter fake configuration or make real calls yet. After selection, confirm support for messages, JSON object output, max_completion_tokens and other adapter fields; verify compatibility/cost with authorized samples. Do not assume all “compatible” services work directly.

The following is an **integration illustration, not a ready startup script**. A must first build `real_services` as Services containing real A/B adapters; `vad_model_path` comes from A's path configuration:

```python
from dataclasses import replace
from meettrace_vad.runtime import build_service
from meettrace_backend.summary import build_from_env

vad = build_service(vad_model_path)
summary = build_from_env()
services = replace(
    real_services,
    vad=vad,
    summary=summary,
    versions=real_services.versions.model_copy(update={
        'vad': vad.version,
        'summary': summary.version,
    }),
)
```

A's real Pipeline uses the same `services`. Existing summary retry connects through `create_app(summary_services=services)`, but this **only supplies retry dependencies and does not automatically start the complete post-upload model workflow**. A must still implement task claiming, model lifecycle, failure recovery, shutdown cleanup and real readiness. Do not mix real services into the `demo=True` mock set or set `processing_ready` true before integration.

Existing orchestration assigns summary revisions; the model must not generate them. Service results continue through existing public validation and transactional publication. New transcripts stale old summaries; failures retain completed transcripts; retries execute summaries only. Standalone `run_summary.py` outputs JSON without database writes and cannot replace production orchestration.

## 5. B: receive VAD and merge transcripts

B's speaker service receives predicted SpeechIntervals from A without replacing them with manual speech intervals or true speaker counts. Intervals use original-recording time, without restarting from zero after cropping/removing silence. Empty speech follows the existing Pipeline empty-result path.

Preserve these conventions when merging TranscriptResult so summaries/playback connect reliably:

- meeting_id, transcript_revision and stable segment_id match the current result.
- Text comes from recognition, without polishing/rewriting for summaries; word identity/coverage follows public contracts.
- Unknown, overlapping and uncertain attribution retains needs_review; unreliable times are null, never fabricated.
- Speaker labels apply only within the meeting and do not imply real names.

C summaries directly consume B's TranscriptResult; B needs no new summary input format. Summary source_segment_ids reference its segment_id values. Playback times come from current transcript queries, not summary generation.

## 6. B: web, retry and export integration

Existing pages/APIs implement the main behaviors; no public schema change is required here. Focus integration checks on:

| Scenario | Expected page/API behavior |
| --- | --- |
| Summary complete | Show key points, decisions and actions; do not default unknown owner/due_date |
| Source click | Read times from current transcript; clear filters hiding sources and locate them; untimed sources locate text only |
| Summary failure | Transcript remains readable, playable and exportable; retry requests only summaries |
| Unconfigured service | Show explicit unavailability; never present mock content as real results |
| Transcript update | Old summary becomes stale; do not show mismatched sources; regeneration binds current revision |
| Export | Explicitly pass current version; include only current completed summaries; conflicts prompt reload |

Existing references and genuine excerpts do not establish semantic correctness. Pages must not claim summaries are fact-checked; C organizes manual evaluation. Frontend installation reported 10 vulnerabilities (2 low, 2 moderate, 4 high, 2 critical). B should assess impact and fix/regress through their branch workflow; this is that audit's count, not a count of confirmed exploitable vulnerabilities.

## 7. Service limits and joint observations

- VAD candidates were selected by dev F1; false positives decrease against the energy baseline but recall drops. A/B must inspect effects of missed short responses on ASR, speakers and actions; test is not used for tuning.
- Summaries default to 12,000 UTF-8 bytes per chunk, at most 32 chunks, split at complete segments. This is not a token budget; check provider context limits after selection.
- Oversized segments/excess total chunks fail before calls, without dropping the tail. Any chunk failure prevents partial summary publication.
- Exact-text deduplication merges sources; semantic duplicates with different wording and cross-chunk conflicts may remain, without guaranteed global semantic correction.
- References containing needs_review clear owner; non-null owner/due_date require source evidence, but human review must still check interpretation.
- At most two HTTP attempts per chunk by default; timeout retries may incur duplicate charges. Overall deadlines/cancellation are cooperative and cannot instantly stop active network reads or NumPy calls.
- Original-audio workers do not support macOS. Formal backend integration runs on supported Windows/Linux; standalone local tests do not replace full acceptance.

## 8. Recommended integration order and acceptance

1. **C → A/B**: share code and verified runtime.npz; A verifies loading and B confirms interval interfaces.
2. **A+B+C**: run real VAD→ASR/alignment→speaker→transcript on an authorized short recording on a supported platform. Check original times, empty speech, short responses and uncertainty markers. Verify transcription first, without fabricated summary success.
3. **A+C**: after provider selection/configuration, use a few authorized transcripts to verify summary compatibility, sources, versions, cancellation/failure and budgets; then register the same service for full workflow and summary retry.
4. **B+C**: verify source navigation, failure preserving transcripts, stale summaries and export versions against the user guide; retain actual screenshots/records.
5. **A coordinates**: verify ordinary uploads complete the real workflow, restart/failure recovery and health. C performs manual evaluation on fixed samples. Claim full workflow availability only after these checks pass.

After installing relevant test dependencies, run offline regressions from the repository root:

```bash
python -m pytest SystemCode/tests/test_vad_service.py SystemCode/tests/test_vad_baseline.py SystemCode/tests/test_public_contracts.py SystemCode/tests/test_summary_service.py -q
```

In `SystemCode/frontend`, run `npm ci`, `npm run lint`, `npm run test:ci`, `npm run build`. Existing records: 100 VAD/public-contract tests, 31 summary tests and 84 frontend tests passed. This does not mean all were rerun here or the complete real-model E2E passed.

For integration issues retain code commit, platform, meeting_id, result versions, service versions, stage, request_id and expected/actual behavior. Do not put secrets or unauthorized meeting text in shared records. Assign model/service defects to C, lifecycle/storage to A, and speakers/merging/pages/export to B.

## 9. Details

- [VAD service handover and standalone CLI](../SystemCode/models/vad/HANDOFF.md)
- [Summary configuration, budgets and integration](../SystemCode/backend/meettrace_backend/summary/README.md)
- [Public orchestration protocol and version transactions](../SystemCode/backend/meettrace_backend/pipeline/README.md)
- [Installation and user guide](../ProjectReport/INSTALLATION_AND_USER_GUIDE.md)
- [Manual summary evaluation and page acceptance checklist](C_EVALUATION_PLAN.md)
