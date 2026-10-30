# Shared AMI development subset for A step 6

A/B/C use the [frozen manifest](ami.selected.json), splitting complete meeting series before cropping. This step downloaded, decoded and validated 16 recordings and their linked transcription annotations. It did not train models, prepare model-specific crops, download models or run inference. This development subset is not a complete AMI benchmark or a model-performance result.

## Selection, sources and license

Use the official **Scenario-only** partition: train ES2002 and ES2005, development ES2011, test ES2004. Retain a/b/c/d in each series, giving 8/4/4 meetings. The [official partitions](https://groups.inf.ed.ac.uk/ami/corpus/datasets.shtml) also include Full-corpus and Full-corpus-ASR. Although these series retain the same roles there, describe this selection as a Scenario-only development subset. ASR/VAD/speaker crops inherit the meeting split; do not split them randomly by task.

Input is the single **Array1-01 distant room microphone**, at 16 kHz mono PCM16. End-to-end inference receives audio only, without headset recordings, true speaker counts, identities or reference speech intervals. The [signal documentation](https://groups.inf.ed.ac.uk/ami/corpus/signals.shtml) and `corpusResources/meetings.xml` provide participant mappings. A/B/C/D are per-meeting NXT agents, not persistent physical identities: the C/D mapping changes in ES2002d. The reader must obtain `global_name` for each meeting. Checks verify official partition membership, all four meetings per series, a stable physical participant set within each series and no participants shared across splits.

The [official download](https://groups.inf.ed.ac.uk/ami/download/) manual annotations 1.6.2 package (license updated 2017-04-10, with content from the 2014 release) and recordings use [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribute **AMI Meeting Corpus, AMI Consortium**, link the corpus and license, and describe changes. Retain the original README and `LICENCE.txt` locally. The README's older content version 1.7 is not the download-package version. Automatic annotations, video, other channels and the complete corpus were not downloaded.

The manifest fixes official HTTPS URLs, observed complete-file byte sizes and SHA256 values. Every checksum is **locally observed, not an upstream-published checksum**. Changed source content fails validation rather than silently replacing the cache.

## Verified size

The tracked [shared audit](ami.audit.summary.json) contains only IDs, splits, times, hashes, statistics, anomalous annotation IDs and provenance. Audio, XML, transcript text and participant statements remain in ignored Dataset.

| Split | Complete series | Meetings | Actual PCM seconds |
| --- | --- | --- | --- |
| train | ES2002, ES2005 | 8 | 15418.4640625 |
| dev | ES2011 | 4 | 6293.504125 |
| test | ES2004 | 4 | 7951.50675 |
| Total | 4 series | 16 | 29663.4749375 (about 8.24 hours) |

Original recordings total 949237016 bytes; the manual ZIP is 22887865 bytes. Only 131 files are extracted: 64 words files, 64 segments files, meetings.xml, README and LICENCE. There are 98850 word-layer events, including 81233 lexical words, and 7564 transcription segments. Physical participant counts are 8/4/4 for train/dev/test, with zero cross-split overlap. Durations come from complete WAV frame reads, not nominal metadata: ES2005a is nominally 958 seconds but actually 477.877375 seconds. No zero padding or truncation is used to match nominal durations, and the public 3600-second/200 MiB policy remains unchanged.

## Label definitions and anomalies

The [official transcription documentation](https://groups.inf.ed.ac.uk/ami/corpus/transcription.shtml) describes manually transcribed/reviewed words with word/phoneme timing from automatic forced alignment. These are not manually precise word boundaries. Transcriber segments start from energy-based segmentation and are manually adjusted. The module retains source files, NXT IDs, original time attributes and timing provenance; it does not align or invent timestamps.

`read_meeting()` provides each agent's complete word-layer events, lexical text, linked segments, speaker reference intervals and physical participant ID. It supports NXT namespaces and single-ID/range hrefs in document order. Missing/duplicate IDs, misplaced meeting/agent data, broken or duplicate references and unlinked events are rejected. Word and lexical-segment times must be finite, ordered and within the actual audio.

Punctuation, vocalsound, nonword, gap, disfmarker and transformerror remain events; punctuation is excluded from lexical text. Missing source timestamps are explicitly `not_supplied`. The selected data has 13 nonlexical events with reversed times and one reversed ES2011c.C segment linked only to nonlexical events. Preserve `source_raw_time`, reason and `time_validity=invalid_excluded`, leave usable timestamps empty, list each in the audit and exclude them from reference intervals. Any invalid time in a lexical segment still fails, rather than being repaired silently or filled from neighboring words.

**Speaker reference** uses transcriber segments containing lexical speech, retaining speaker-specific intervals and overlap. **VAD reference union** is their union across speakers, including pauses within segments and excluding purely nonlexical segments. These are neither exact phoneme boundaries nor model predictions. Differences between word and linked-segment boundaries are audited separately (currently zero). Downstream use of a different scoring definition must be documented.

## Commands and outputs

Use the declared backend dependencies, including PyAV 18.1.0 and NumPy 2.3.4. System FFmpeg and new model dependencies are unnecessary. Activate the project environment and run from the repository root:

```bash
python SystemCode/data/run.py plan
python SystemCode/data/run.py download
python SystemCode/data/run.py prepare
python SystemCode/data/run.py validate
```

From any working directory, use `python <repo>/SystemCode/data/run.py ...`; default paths resolve from the repository. Only download accesses the network; prepare/validate require complete local sources. `--dataset-root Dataset/another-run` must be repository-relative and within ignored Dataset. Absolute paths, `..`, symlinks and Windows junctions/reparse points are rejected. `--manifest <path>` accepts another reviewed manifest, with relative paths also anchored to the repository, while enforcing the same four complete series, partitions and channel. CI uses original small fixtures with the same manifest shape without changing the selection policy. Failure returns nonzero; Ctrl+C/SIGTERM cancellation returns 130. Network connect/read cancellation can wait for the 30-second socket timeout.

```text
Dataset/                            Entire directory ignored by Git
  raw/
    ami_public_manual_1.6.2.zip      Complete manual package with fixed hash
    <meeting>.source.json           Complete-download observations
    audio/<meeting>.Array1-01.wav   Fixed official room channel
    annotations/                    Selected XML and original license
  prepared/ami-selected-v1/
    <meeting>.wav                   Standard PCM from the step 5 decoder
    <meeting>.audio.json            Decoder/source hashes/PCM frames/normalized hash
    <meeting>.reference.json        Words/events/segments/identities/reference intervals
    references.index.json           Label and scoring index
    inference.audio-only.json       Audio paths/hashes, IDs, splits and durations only
  runs/ami-selected-v1.audit.json    Complete checks and source anomalies
```

Each unique temporary file is written fully before atomic hard-link publication. Existing outputs are not overwritten: identical content can be reused; conflicting content fails. A complete cache skips the network only after hash/size checks. Recovery downloads missing files only; interrupted files restart rather than joining unverified byte ranges. Limits are 200 MiB per file (32 MiB for manual annotations), three attempts, a 30-second socket timeout and a 900-second deadline per attempt. Redirects to nonofficial HTTPS locations are rejected. Every ZIP entry is checked for unsafe paths, duplicate/case collisions, special files, file counts, expanded size and compression ratio before selected files are streamed out. CRC/truncation errors fail. Ordinary failure or cancellation removes only this run's random temporary file. Hard termination can leave ignored temporary files; unknown files are not recursively cleaned up.

Audio reuse still verifies source identity, normalized hash, complete PCM and PreparedAudio rate/channel/sample count/duration/PTS. It retains the step 5 decoder's 120-second timeout and 3600-second/200 MiB limits. The full index is published after all 16 audio/reference pairs succeed. Repeat prepare to recover partial failures; investigate conflicting outputs or use a new Dataset subdirectory rather than overwriting automatically. Validate rechecks sources, extracted ZIP content, prepared PCM, references and audits without writing.

## B/C reading and handoff scope

Add SystemCode/data and SystemCode/backend to the Python import path (pytest is already configured):

```python
from meettrace_data.index import SharedDataset
from meettrace_data.manifest import REPOSITORY

data = SharedDataset(REPOSITORY / "Dataset")
reference = data.reference("ES2002a")        # Training/scoring labels, never end-to-end inference input.
audio_inputs = data.inference_inputs("test") # Audio only, with PCM/provenance verification.
crop = data.crop("ES2002a", 10.0, 12.0)      # Original timeline; inherits train split and series.
```

The reader binds the canonical manifest SHA256 and standard meeting paths, rejecting stale indexes, misplaced audio, modified durations or incorrect reference provenance. Reading one meeting does not rescan the corpus; use validate for complete checks. All ASR/VAD/speaker crops inherit the split through `crop_identity()` / `SharedDataset.crop()`; there is no independent random crop-splitting interface. Train prepares task-specific labels, dev selects parameters and test is for final scoring. This step provides shared references, indexes and time mapping only. It did not generate Whisper pairs, non-overlapping speaker-training crops or frame-level VAD labels, nor implement models, the complete pipeline or paid APIs.

`test_shared_ami_data.py` generates original small XML and pulse-PCM fixtures. It covers offline prepare/resume/validate for 16 meetings, real CLI calls across working directories, NXT/source anomalies, split/physical-participant leakage, downloads/ZIP/cache/cancellation/collisions, misplaced indexes/durations and Windows junctions. CI downloads neither AMI nor models. The 19 public schemas retain their shapes; existing HTTP/storage/audio tests and 47 infrastructure checks continue to run. Remote results are recorded in the step's PR.
