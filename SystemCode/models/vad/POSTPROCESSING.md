# C to B VAD postprocessing and TCN comparison

2026-10-26: Explicit postprocessing was added after feedback that predicted VAD increased DER. The original CNN default, weights and model.lock remain unchanged. The new candidates still need B's real speaker DER evaluation.

## Suggested comparison order

1. Original CNN without smoothing, plus B's existing 0.5-second filter: the current baseline.
2. **TCN threshold 0.075 with VAD intervals shorter than 0.5 seconds removed**: the preferred candidate.
3. Original CNN threshold 0.15, 21-frame median filtering and removal of intervals shorter than 0.5 seconds: a CNN alternative.
4. TCN with 21-frame median filtering and removal of intervals shorter than 0.5 seconds: an additional fragmentation candidate.

Keep B's ECAPA weights, clustering configuration, speaker-count estimation and DER scoring fixed. Compare missed speech, false alarms, confusion and per-meeting counts with a 0.25-second collar. Frame F1 cannot be converted to DER. Reference VAD is only for a separate oracle component comparison, not real inference.

## Optional wrapper for the CNN service

```python
from meettrace_vad.runtime import build_service
from meettrace_vad.postprocessing import Postprocessing, PostprocessedVadService

raw_vad = build_service(cnn_model_path)
vad = PostprocessedVadService(raw_vad, Postprocessing(
    median_frames=21, max_gap_sec=0.0, min_speech_sec=0.5,
))
# vad(recording, context) -> SpeechIntervals
# A registers vad.version in Services.versions.vad, not raw_vad.version.
```

Export public interval JSON from the repository root:

```bash
python SystemCode/models/vad/run_inference.py --model SystemCode/models/vad/bundle/runtime.npz --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --meeting-id ES2011a --median-frames 21 --min-speech-sec 0.5
```

Omitting postprocessing parameters preserves the original version exactly. Processing runs after inference using only audio and predictions, without reference labels.

## TCN standalone CLI for B's evaluation

Install the optional PyTorch dependency described in [candidate instructions](candidates/README.md), then run:

```bash
python SystemCode/models/vad/candidates/inference.py --model tcn --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --meeting-id ES2011a --min-speech-sec 0.5
```

Add `--median-frames 21` for the median candidate; omit `--min-speech-sec` for original TCN. GPU hosts can add `--device cuda`; C had not verified CUDA locally. `--meeting-id` produces public SpeechIntervals on standard output. Save the JSON and pass it to the existing speaker service:

```python
from pathlib import Path
from meettrace_contracts import SpeechIntervals
speech = SpeechIntervals.model_validate_json(Path(candidate_json).read_text())
# recording must identify the same meeting and normalized audio, with matching duration and original timeline.
result = speaker(recording, speech, context)
```

This was B's independent evaluation entry point; full HTTP lifecycle registration was not part of this handoff. Do not label TCN intervals with a CNN version. TCN weights are tracked in Git; local experimental checkpoints need not be downloaded.

## Exact behavior and B's existing filter

- Median filtering uses an odd-length window of 20 ms frames. A 21-frame window covers 420 ms, with 10 frames (200 ms) of context on either side and replicated edges. It is offline and non-causal.
- Order: median filter, fill internal short gaps, then remove short speech. Only gaps bounded by speech on both sides and no longer than max_gap_sec are filled. Intervals never extend beyond the recording.
- Remove intervals strictly shorter than min_speech_sec; retain those exactly 0.5 seconds long. The final frame uses its actual sample count.
- The inference version includes a policy hash; parameter changes produce a new version. Inputs are not modified in place.
- Defaults are `median_frames=1, max_gap_sec=0, min_speech_sec=0`. These candidates add no gap filling, to limit merging across speaker boundaries and additional false positives.
- B can retain `bridge_gap_sec=0, min_speech_sec=0.5` for equivalent conditions. Repeating the same 0.5-second filter after VAD is idempotent. Different gap-filling policies are different configurations.
- Even for candidates without short-segment removal, record statistics before and after B's filter. VAD interval counts and split SpeakerTimeline interval counts are different quantities.
- Median filtering can remove real short replies or fill brief pauses. Check per-meeting recall, DER, speaker counts and boundary errors as well as the development-set trend.

## Evidence and delivery scope

C ran 128 development comparisons on fixed ES2011a-d using original CNN/TCN, four median windows, four gap lengths and four minimum durations, retaining raw per-meeting counts. Test data was not read. Experimental scripts, grid results and the eight-configuration by four-meeting interval package for B remain local and are handed over by C. Per-round experiment reports are separate from the project report.

B's selected fine-tuned weights and DER script were unavailable on C's machine, so real DER was not measured for these candidates. B should return the code version, VAD model_version, speaker version, collar/overlap policy, per-meeting P/R/F1 and DER breakdown. New postprocessing remains off by default pending joint acceptance.

Update on 2026-10-27: TCN now has a formal `VadService` builder; see the [TCN service handoff](HANDOFF.md#tcn-service-wrapper-added-on-2026-10-27). This removes the earlier CLI-only limitation. A must still explicitly assemble it into the HTTP lifecycle. The fixed service applies the 0.5-second filter internally.
