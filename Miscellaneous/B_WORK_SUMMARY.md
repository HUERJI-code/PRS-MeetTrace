# B work summary and future plan

B's deliveries and historical metrics retain their original definitions. A's unpublished local candidate reuses B speaker while A builds coarse transcripts directly, bypassing B word-level merging; the real B/C chain remains untested. See [processing routes, invocation prerequisites and validation boundaries](A_PROCESSING_ROUTES.md).

Updated: 2026-10-27. B owns the ECAPA-TDNN speaker model, clustering/count estimation, word-level attribution and final transcript merging. Since 2026-10-21, B also owns the React frontend transferred from C and implemented summary retry/export interfaces; since 2026-10-27, B owns the user guide (see [allocation](TEAM_WORK_ALLOCATION.md)).

This document records deliveries, code locations and interface status. See the [speaker guide](../SystemCode/models/speaker/README.md) for selection results. Samples, training/evaluation scripts and per-run records remain local in `SystemCode/experiments/` and `Dataset/local-research/speaker/` under project rules. Except B6, numbers are dev (ES2011a–d) component experiments using reference VAD unions for speech and AMI reference alignment for word times. B6 evaluated test (ES2004a–d) once after freezing configuration.

## 1 Completed

### Speaker model and transcripts (B1–B5)

| ID | Content | Results/location |
| --- | --- | --- |
| B1 | Speaker training samples | Single-speaker non-overlapping segments from shared train (ES2002/ES2005, eight physical speakers) and dev, inheriting meeting splits; scripts/samples remain local |
| B2 | ECAPA-TDNN fine-tuning | SpeechBrain `spkrec-ecapa-voxceleb` pinned commit/SHA256; AAM-softmax, centroid-initialized classifier, first two blocks and BatchNorm statistics frozen, speaker-balanced sampling. Selected v6 epoch 16, dev EER 19.84% → 18.11%. Early v1–v3 were invalid because frozen parameters/BatchNorm statistics changed; recorded and discarded |
| B3 | Sliding windows/embeddings | 1.5 s windows, 0.75 s hop, restricted to speech intervals with original-recording seconds; `diarization/` and `models/speaker/meettrace_speaker/embedder.py` |
| B4 | Clustering/count | Cosine average-link AHC, threshold 0.80; clusters below min(150 s, 10% of window speech) merge into nearest cluster. DER (0.25 s collar, overlap included) pretrained 18.67% → fine-tuned 16.98%, confusion 7.14% → 5.45%, correct count on four versus three meetings. Frozen in `model.lock.json`, version `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5` |
| B4b | C predicted VAD integration | C's Tiny CNN VAD gives dev DER 34.02%; dropping VAD intervals below 0.5 s reduces it to 30.99%, review segments 71% → 21%, correct counts on all four meetings. Bridging pauses increases false positives/confusion and was rejected. See speaker README |
| B4c | VAD candidate retest | With speaker configuration unchanged, C's TCN + dropping <0.5 s reduces dev DER 30.99% → 23.43%; Tiny CNN median filtering offers no gain. Word attribution 84.3–85.1%, insensitive to VAD. 2.0 s windows further reduce DER by 0.3–1.1 pp, but lower word accuracy/review coverage and destabilize count, so were rejected. TCN service is default since 2026-10-27 |
| B5 | Word attribution/merging | `transcript/` `TranscriptMergeService`: attribute by greatest time overlap; never invent times for alignment failures; stable segment IDs `seg-r{revision}-{sequence}`; unknown, uncertain, overlapping and failed cases retain `needs_review`. Word attribution accuracy 83–86% |
| B5b | Review marker improvements | Words within 0.25 s of speaker changes comprise 15% of words but 47% of attribution errors. New change-point review rule (`merge-change-v2`) raises detected errors from 37% to 59%; 44% of flagged words are actual errors. Attribution itself is unchanged |
| B6 | Final component evaluation (test) | Once on ES2004a–d after configuration freeze. TCN predicted VAD + fine-tuning: DER 17.32% (pretrained 18.56%), zero collar excluding overlap 14.27%, correct count on all four meetings, word attribution 87.19% (AMI reference word times). Reference VAD: fine-tuned 12.88%, pretrained 12.78%, essentially tied. Fine-tuning advantage mainly comes from ES2004a and is not a stable improvement. See speaker README |

Real `build_service` processes one dev meeting in about 2 s on GPU. CI uses synthetic audio/fake embedders without models or AMI.

### Frontend and user guide (formerly C3, C4, C6 interface, C8)

`SystemCode/frontend/`: Vite 6, React 18, TypeScript strict, Vitest; one site-wide token/component system. See the [frontend guide](../SystemCode/frontend/README.md).

| ID | Content |
| --- | --- |
| B8 | Project scaffold/contract type generation (`npm run contracts`, CI drift checks); upload (drag/drop, format/200 MiB preflight, measured transfer progress), meeting list, stages/backoff polling and health hints |
| B9 | Transcript/playback: speaker colors/filtering, segment-click playback, playback highlighting/following, speaker-colored timeline, review/overlap/untimed markers and "Needs review" filter. Since 2026-10-27, consecutive same-speaker segments display as turns; markers affecting only part of a turn use inline dashed underlines (ES2011a: 486 rows → 200 turns); narrow screens add export navigation |
| B10 | Summaries: points/decisions/actions, source buttons locate/play cited segments, retry on failure/staleness, mock results labeled "Mock" |
| B11 | Export: Text/JSON, optional summary only when current/completed, same-origin download |
| B13 | User guide: rewrote `ProjectReport/INSTALLATION_AND_USER_GUIDE.md` with eight screenshots (`ProjectReport/images/user-guide/`), covering upload, status, turn transcripts/playback, review markers, filters, summary sources/retry, export and mobile layout; screenshot words come from AMI references, disclosed in the guide |

### Backend interfaces (on A's public entry points)

| ID | Interface | Notes |
| --- | --- | --- |
| B12 | `POST /meetings/{id}/summary/retry` | Synchronously claims summary-only task within request, then runs in background thread; conflicts immediately return 409. `Pipeline.retry_summary` split into `claim_summary`/`finish_summary`. Ordinary startup without a summary service returns 409 `result_not_ready`; `run.py --demo-services` connects mock summaries only for separate demo storage. C SummaryService connects through `create_app(summary_services=...)` |
| B11 | `GET /meetings/{id}/export`, `GET /meetings/{id}/exports/{export_id}` | `exports/` converters: export ID combines format/version; render `ExportDocument` or UTF-8 text from append-only result history; immutable links, no stored export files/database migration |

## 2 Outstanding work and integration

- **VAD switched to TCN (2026-10-27)**: C wrapped TCN in frozen `VadService` on main e36b866 (`meettrace_vad.tcn_runtime.build_service`, epoch 6, threshold 0.075, service drops <0.5 s, version `vad-tcn-e6-88f1e1f91e5f-pp-18a250677939`). B now uses it as predicted VAD input; dev retest DER 23.43% (Tiny CNN 30.99%), word attribution 84.44%, matching candidate exports meeting by meeting; speaker configuration/version unchanged. Remaining integration: A uses it when assembling HTTP `Services`, registering `versions.vad = vad.version` (PyTorch required; see VAD HANDOFF). VAD/speaker configuration is frozen.
- **B6 speaker evaluation**: completed at component level (table above, 2026-10-27). A performs real-ASR/alignment end-to-end evaluation in final B/C integration; B configuration will not change.
- **HTTP model lifecycle**: speaker/merge services implement orchestration protocols, awaiting A's real Services integration into HTTP processing.
- **C integration**: connect SummaryService to summary retry; frontend already displays contract summaries/sources without changes.
- **User guide**: maintained by B. After integration, replace walkthrough screenshots with real ASR/summary results; three react-router runtime high vulnerabilities reported by `npm audit` await upgrade assessment.

## 3 Further model optimization

Ordered by benefit/work. Select only on dev; test is for final evaluation after freeze.

| Priority | Direction | Expected benefit | Cost/dependencies |
| --- | --- | --- | --- |
| 1 | End-to-end retesting/review calibration | Predicted VAD changes speaker-change points/intervals; verify review rules/thresholds remain valid; reselect `change_review_sec`/clustering threshold on dev if needed | Depends on A/C integration; no training |
| 2 | Downstream handling of VAD errors | Evaluated with TCN on dev on 2026-10-27: DER 23.43% comprises overlap misses 11.5 pp, VAD misses 3.9 pp, false positives 3.8 pp, confusion 4.1 pp. Dropping short intervals loses more correct speech; flagging source VAD intervals below 1–2 s mainly flags correct words, with gains within noise. Rejected; configuration unchanged | Complete; if real ASR hallucinates on short intervals after integration, revisit using end-to-end data |
| 3 | Overlap detection | About 11.5% DER and 84% of word-attribution errors occur in overlap, beyond single-label coverage; a pretrained overlap detector could assign a second speaker or at least accurately flag overlap | Large; new dependencies/resource budget |
| 4 | Embedding/clustering improvements | Window length/hop, PLDA or spectral clustering replacing AHC, meeting-level embedding normalization; mainly reduce about 5.5% confusion | Medium; inference/clustering only |
| 5 | More training data/augmentation | Only eight training speakers; fine-tuning mainly adapts distant acoustics. Add AMI series without dev/test participant overlap or MUSAN/reverberation augmentation | Large; A must adjust shared manifests/check participants, affecting A/C experiments |

Dev and test each contain only four meetings/four speakers, so differences of a few tenths of a percentage point are statistically unstable. Reports must clearly distinguish component experiments and end-to-end results.
