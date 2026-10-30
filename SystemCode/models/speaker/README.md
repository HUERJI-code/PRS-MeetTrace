# ECAPA-TDNN speaker model

B's original speaker and WordTimeline merge interfaces remain unchanged. A's unpublished local candidate reuses speaker, with A building coarse turn transcripts directly without B word-level merging; its real full chain remains untested. See [processing routes, invocation prerequisites and validation boundaries](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

Owner: B. Extract ECAPA embeddings from sliding windows inside C's predicted speech intervals, estimate speaker count with cosine average-link hierarchical clustering (AHC), generate anonymous `SpeakerTimeline`, then pass it to transcript merging. The system estimates count independently; inference receives no true counts, AMI references or headset channels.

## Code locations

| Location | Content |
| --- | --- |
| `SystemCode/backend/meettrace_backend/diarization/` | Sliding windows, AHC, minimum-speaker merging, review markers and `SpeakerDiarizationService` (implements orchestration `SpeakerService`); numpy/scipy only |
| `SystemCode/models/speaker/meettrace_speaker/embedder.py` | Hash-verified offline ECAPA embedder and `build_service()`; lazy torch/SpeechBrain imports |
| `SystemCode/models/speaker/model.lock.json` | Pretrained snapshot commit/hashes, selected fine-tuned weight hash, frozen clustering settings and service version |
| `SystemCode/backend/meettrace_backend/transcript/` | `TranscriptMergeService` for word-level speaker attribution/segmentation (implements `TranscriptService`) |
| `SystemCode/tests/test_diarization.py`, `test_transcript_merge.py` | Offline CI tests: synthetic tones/spectral fake embedder and synthetic word/speaker timelines, checked against orchestration merging rules without models/AMI |

See [B work summary](../../../Miscellaneous/B_WORK_SUMMARY.md) for overall progress, integration and future optimization. Sample preparation, fine-tuning, DER evaluation scripts and per-run records remain local under project rules (`SystemCode/experiments/`, `Dataset/local-research/speaker/`), with separate inclusion in the final course package.

## Models and acquisition

- Pretrained: [speechbrain/spkrec-ecapa-voxceleb](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb), Apache-2.0, pinned commit `0f99f2d0ebe89ac095bcc5903c4dd8f72b367286`; five files in `Dataset/checkpoints/speaker/pretrained/`, each checked against lock SHA256 before loading. Hub paths in `hyperparams.yaml` are overridden to local directories, with no runtime network.
- Fine-tuned: AAM-softmax on single-speaker non-overlapping shared train segments (ES2002/ES2005, eight physical speakers), freezing the first two blocks/BatchNorm statistics with speaker-balanced sampling. Selected weights `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors` (83 MB), SHA256 `b620444c…bb10`, full value in lock. Weights stay outside Git history, published as a repository GitHub Release attachment; mismatched hashes reject loading.

Acquire weights from repository root (repository access required):

1. Fine-tuned weights: open repository Release `speaker-ecapa-ft-v6e16`, download `ecapa-ft-v6-epoch-16.safetensors`, save as `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`. With authenticated GitHub CLI:

   ```bash
   gh release download speaker-ecapa-ft-v6e16 -p 'ecapa-ft-v6-epoch-16.safetensors' -O Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors
   ```

2. Pretrained snapshot (pinned commit, `huggingface-hub` already in inference dependencies):

   ```bash
   python -c "from huggingface_hub import hf_hub_download as d; [d('speechbrain/spkrec-ecapa-voxceleb', f, revision='0f99f2d0ebe89ac095bcc5903c4dd8f72b367286', local_dir='Dataset/checkpoints/speaker/pretrained') for f in ('hyperparams.yaml', 'embedding_model.ckpt', 'mean_var_norm_emb.ckpt', 'classifier.ckpt', 'label_encoder.txt')]"
   ```

3. Verification: `build_service` checks every lock SHA256 during loading and fails on mismatch. Optionally first run `sha256sum Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors` (Windows: `Get-FileHash`).

Installation (Python3.11+, CUDA; not installed in CI):

```bash
python -m pip install -r SystemCode/backend/requirements.txt
python -m pip install -r SystemCode/models/inference/requirements-cuda.txt
python -m pip install torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r SystemCode/models/speaker/requirements-runtime.txt
```

## Inference and assembly

```python
from meettrace_speaker.embedder import build_service
from meettrace_vad.tcn_runtime import build_service as build_vad

vad = build_vad()                                      # C's TCN VadService, drops <0.5 s internally
speaker = build_service(REPOSITORY, device='cuda:0')   # SpeakerDiarizationService
speaker(recording, vad(recording, context), context)
# Services(versions=Versions(..., vad=vad.version, speaker=speaker.version, ...), vad=vad, speaker=speaker, ...)
```

Predicted VAD input uses C's TCN service (`vad-tcn-e6-88f1e1f91e5f-pp-18a250677939`; installation in [VAD handover](../vad/HANDOFF.md#tcn-service-wrapper-added-on-2026-10-27)). Dev retest through this service gives DER 23.43%, word attribution 84.44%, matching candidate exports meeting by meeting. This service's0.5 s filtering matches TCN internal filtering; repeating it changes nothing. Tiny CNN remains accepted input but gives dev DER 30.99%.

Add `SystemCode/backend`, `SystemCode/data`, `SystemCode/models/speaker` to import paths (pytest already configured). Inputs are only `Recording` and predicted `SpeechIntervals`; output is `SpeakerTimeline` on original-recording seconds, version `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5`, never prefixed `mock-`. Loop `context.check()` supports cooperative cancellation.

Processing rules:

- Drop input intervals below 0.5 s (`min_speech_sec`) first: C frame-level VAD has no smoothing and short fragments are often false positives. Keep pause bridging `bridge_gap_sec` at 0 (reasons below).
- Windows 1.5 s, hop 0.75 s, only inside speech intervals; right-align final windows to cover tails. Intervals below 0.5 s are not embedded separately.
- AHC cosine-distance threshold 0.80; merge clusters with speech below min(150 s, 10% of total window speech) into the nearest cluster. Remaining clusters define count. The10% cap prevents the absolute150 s minimum from merging true speakers in short recordings.
- Assign each window to nearest centroid; nearest/second-nearest similarity difference <0.05 marks `uncertain`. Short intervals without windows inherit an adjacent speaker within 1 s and mark `uncertain`, otherwise `speaker_id=null`; both have `needs_review=true`.
- Labels number by first occurrence as `Speaker 1`…, valid only within this recording. Single-channel clustering does not detect overlapping speech; `overlap` is always false. No speech returns empty lists.

## Transcript merging (TranscriptService)

`TranscriptMergeService` in `SystemCode/backend/meettrace_backend/transcript/` implements orchestration `TranscriptService`, combining A `WordTimeline` and this module's `SpeakerTimeline` into `TranscriptResult`, version `merge-change-v2`. Public DTO dependencies only, no models:

```python
from meettrace_backend.transcript import TranscriptMergeService

transcript = TranscriptMergeService()
# Services(versions=Versions(..., transcript=transcript.version, ...), transcript=transcript, ...)
```

- Attribute aligned words to the speaker interval with greatest overlap; another speaker covering ≥30% marks `overlap`. Review-needed intervals mark words `uncertain`. Words outside all intervals inherit nearest speakers within 0.5 s and mark `uncertain`, otherwise `speaker_id=null`.
- Speaker-change points are midpoints between adjacent different-speaker intervals; same-speaker splits and `speaker_id=null` intervals are excluded. Words within≤0.25 s (`change_review_sec`) mark `uncertain`. On dev, these are15% of words but47% of attribution errors.
- Failed words preserve text/order with both times null; inherit a speaker only when preceding/following aligned speakers agree, marking `uncertain`; otherwise unknown. Failed words form separate segments, preserving neighboring segments' playback times.
- Segment on speaker changes, review-state changes, aligned/failed transitions, pauses >1 s, spans above 30 s or60 words. Do not split words/rewrite text. Aligned segment boundaries come from first/last words.
- `segment_id` is `seg-r{revision}-{sequence}`, stable within a transcript revision; `speakers` is unchanged from `SpeakerTimeline`. Unknown, uncertain, overlapping or failed segments all have `needs_review=true`.

## Selection results (dev, component experiments)

Select parameters only on dev (ES2011a–d, four speakers/meeting); test unused. Speech input is reference VAD union; repeat end-to-end evaluation after connecting C predicted VAD. DER uses10 ms frames and optimal one-to-one mapping.

| Encoder | Threshold | DER (0.25 s collar, overlap included) | DER (zero collar, overlap excluded) | Estimated counts |
| --- | --- | --- | --- | --- |
| Pretrained | 0.82 | 18.67% | 10.19% | 4, 4, 4, 4 |
| Fine-tuned v6 epoch16 (selected) | 0.80 | 16.98% | 8.12% | 3, 4, 4, 4 |

Both use min(150 s, 10%). About11.5% is second-speaker misses during overlap, beyond single-label coverage; fine-tuning reduces confusion7.14%→5.45%.

## Limitations

- Only eight training speakers; fine-tuning mainly adapts AMI distant acoustics. Dev/test each have four speakers, making few-tenths-of-a-point differences statistically unstable.
- The150 s minimum was tuned on18–33 minute meetings; low-participation speakers may merge (ES2011a undercounts by one).
- Predicted VAD false positives/misses directly propagate: C Tiny CNN gives DER about 1.8× reference VAD, TCN candidate about 1.4×; see below.
- Word-attribution component checks (dev, AMI reference word times/reference VAD) give about 83–86% accuracy. `merge-change-v2` flags about 17–23% of words, covering53–70% of attribution errors (v1:9–14%/31–49%). Remaining errors mainly involve overlap words assigned to the dominant speaker by a single-label system. Review changes split segments, increasing counts by about one quarter. Real ASR/CTC word times and predicted VAD have been used in limited real HTTP functional acceptance; broad quantitative attribution evaluation on those inputs remains outstanding.

## Review-marker selection (dev, component experiments)

Same inputs (AMI reference word times/reference VAD union/selected speaker service); test unused. Consider only inference-available `SpeakerTimeline` cues: centroid similarity gap (`review_margin`), distance to speaker-change points and turn length. Selection requires at least40% of flagged words to be actual errors (otherwise flags lose value), then maximizes error coverage.

| Method | Flagged fraction | Error coverage | Flag precision |
| --- | --- | --- | --- |
| v1: margin 0.05 only | 11.5% | 37.1% | 48.1% |
| **v2: margin 0.05 + change point0.25 s (selected)** | **19.9%** | **58.8%** | **44.1%** |
| Add turns <2 s | 23.2% | 64.7% | 41.6% |
| Only widen margin to 0.15 | 31.6% | 71.2% | 33.7% |

Selected precision is≥42% on all four meetings, coverage53–70%. The turn-rule variant falls below 40% on one meeting and adds a parameter fitted on only four meetings, so was rejected. `review_margin`, speaker configuration and version `ecapa-ft-v6e16-ahc0.80-ms150-f0.10` stay unchanged; only merge version becomes `merge-change-v2`. About84% of attribution errors lie in reference-labeled overlap, requiring overlap detection for further reductions.

## Predicted VAD input processing (dev, component experiments)

Replace speech input with C `vad-tinycnn-v2-e6-t0.15-zero-v1` (`SystemCode/models/vad/bundle/runtime.npz`), keeping speaker/clustering unchanged; test unused. Direct input has1300–2300 intervals/meeting. Intervals below 0.5 s cannot be embedded, inheriting neighbors or `speaker_id=null`; 71% of segments need review.

Dev sweeps: pause bridging0–1 s, minimum interval 0–3 s:

| Input | DER (0.25 s collar) | Miss / false alarm / confusion | DER (zero collar, overlap excluded) | Segments | Needs review | Estimated counts |
| --- | --- | --- | --- | --- | --- | --- |
| Reference VAD | 16.98% | 11.53 / 0.00 / 5.45 | 8.13% | 1699 | 32% | 3, 4, 4, 4 |
| Predicted VAD, direct | 34.02% | 19.10 / 10.13 / 4.79 | 30.81% | 6959 | 71% | 4, 4, 4, 4 |
| Predicted VAD, bridge pauses≤0.5 s | 35.56% | 13.30 / 16.24 / 6.02 | 33.41% | 2331 | 34% | 4, 4, 5, 5 |
| **Predicted VAD, drop<0.5 s (selected)** | **30.99%** | 21.95 / 4.90 / 4.14 | **26.90%** | 2494 | 21% | 4, 4, 4, 4 |

- Bridging reduces fewer misses than added false positives; cross-change windows increase confusion. Count overestimation starts at bridging≥0.3 s, so reject bridging.
- Dropping short intervals mainly removes false positives. From0.75 s, increased misses exceed reduced false positives (at 1.0 s, DER 32.86%, ES2011a undercounts by one). Bridging0.1 s + dropping0.75 s gives30.83%, insignificant across four meetings with an extra parameter, so rejected.
- Under reference VAD, selected rules barely change results (8.12%→8.13%). Remaining gaps arise from VAD misses/false positives and annotation definitions counting short within-turn pauses as speech. Further improvement needs C VAD changes or joint smoothing evaluation.

## C VAD candidate retest and configuration review (dev, component experiments)

C supplied VAD postprocessing/TCN candidates on main 82a44eb (`SystemCode/models/vad/POSTPROCESSING.md`). Speaker model, clustering and version `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5` unchanged; test unused.

| VAD method | DER (0.25 s collar) | Miss / false alarm / confusion | DER (zero collar, overlap excluded) | Estimated counts |
| --- | --- | --- | --- | --- |
| Raw Tiny CNN (current default) | 30.99% | 21.95 / 4.90 / 4.14 | 26.90% | 4, 4, 4, 4 |
| Tiny CNN +21-frame median +drop<0.5 s | 30.72% | 17.92 / 8.10 / 4.70 | 27.03% | 4, 4, 4, 4 |
| **TCN +drop<0.5 s** | **23.43%** | 15.48 / 3.83 / 4.12 | **19.16%** | 3, 4, 4, 4 |
| TCN +21-frame median +drop<0.5 s | 23.74% | 14.91 / 4.47 / 4.36 | 19.69% | 3, 4, 4, 4 |
| CNN+GRU +drop<0.5 s | 26.65% | 15.34 / 5.45 / 5.86 | 23.33% | 4, 4, 4, 4 |

TCN is best or near-best on every meeting; median filtering helps neither model. TCN undercounts ES2011a by one, matching reference VAD. TCN thresholds were also selected on these four dev meetings.

2026-10-27: C wrapped TCN +drop<0.5 s as frozen `VadService` (main e36b866); speaker now uses it as predicted VAD. Dev retest matches the table's TCN row meeting by meeting (DER 23.43%), word attribution 84.44%; speaker configuration/version unchanged. A still owns HTTP assembly.

Word attribution (AMI reference word times, `merge-change-v2`) is insensitive to VAD:

| Speech input | Accuracy | Review words | Errors flagged | Flag precision |
| --- | --- | --- | --- | --- |
| Reference VAD | 85.08% | 19.9% | 58.8% | 44.1% |
| Tiny CNN | 84.31% | 19.3% | 55.6% | 45.2% |
| TCN +drop<0.5 s | 84.44% | 19.8% | 60.4% | 47.5% |

Predicted VAD misses mainly pauses/overlap edges, where actual words rarely fall. Word accuracy drops less than 1 pp, far less than DER changes. Retest with actual ASR/CTC word times is still needed.

Further TCN-output sweeps covered bridging, minimum interval, window length, threshold and minimum speaker duration. Windows 2.0 s/hop 1.0 s/threshold 0.78 reduce DER 0.3–1.1 pp across all three inputs (reference VAD15.87%, Tiny CNN30.68%, TCN22.85%), but word accuracy drops0.3–0.5 pp and review error coverage drops7–8 pp (reference 58.8%→50.7%). With2.0 s windows and0.5/0.75 s hops, one meeting's count flips between four/three. Differences are unstable across four meetings, and users see word-level transcripts/review prompts; reject changes and retain configuration.

## Final evaluation (test, component experiments, 2026-10-27)

Freeze configuration first (commit 1144d4e; speaker/VAD lock SHA256 values recorded locally), then evaluate test (ES2004a–d, four speakers/meeting) once. Before running, the same script reproduced known dev results (TCN23.43%, reference VAD16.98%). Fine-tuned encoder uses locked configuration; pretrained retains its dev-selected threshold 0.82, otherwise identical. Word attribution uses AMI reference word times/`merge-change-v2`; A supplies real-ASR-time end-to-end results during integration.

| Speech input | Encoder | DER (0.25 s collar) | Miss / false alarm / confusion | DER (zero collar, overlap excluded) | Estimated counts | Word attribution | Review words | Errors flagged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TCN predicted VAD | Pretrained | 18.56% | 11.11 / 4.22 / 3.24 | 15.64% | 4, 4, 4, 4 | 85.98% | 13.75% | 47.97% |
| **TCN predicted VAD** | **Fine-tuned (selected)** | **17.32%** | 11.11 / 4.22 / 2.00 | **14.27%** | 4, 4, 4, 4 | **87.19%** | 12.34% | 45.03% |
| Reference VAD | Pretrained | 12.78% | 9.44 / 0.00 / 3.34 | 5.41% | 4, 4, 4, 4 | 86.59% | 13.11% | 45.16% |
| Reference VAD | Fine-tuned | 12.88% | 9.44 / 0.00 / 3.43 | 5.42% | 5, 4, 4, 4 | 86.35% | 12.46% | 43.58% |

Per-meeting DER (0.25 s collar, a/b/c/d): TCN+pretrained34.69/14.98/13.92/20.88; TCN+fine-tuned27.09/14.55/13.91/20.15; reference VAD+pretrained23.65/9.48/10.10/14.86; reference VAD+fine-tuned26.34/8.97/9.97/14.74.

- Under the primary definition (TCN predicted VAD), fine-tuning reduces DER 1.24 pp and raises attribution 1.21 pp, all from reduced confusion. Nearly all advantage comes from ES2004a (34.69%→27.09%); other meetings differ0–0.7 pp.
- Reference VAD results are essentially tied; fine-tuning overcounts ES2004a by one (five speakers, DER 26.34%). ES2004a is shortest (17.5 minutes); counts are input-sensitive, matching dev ES2011a.
- Conclusion: fine-tuning is no worse than pretrained on test, but its advantage depends on one meeting and is not a stable improvement. Retain the fine-tuned selection made on dev, without changing it based on test.
- Test DER is below dev (17.32% versus 23.43%), with fewer misses (11.11 versus 15.48 pp) and less confusion (2.00 versus 4.12 pp); these reflect meeting differences, not tuning.
- Predicted VAD increases DER about 4.4 pp over reference VAD, including4.22 pp false alarms and1.67 pp additional misses.
