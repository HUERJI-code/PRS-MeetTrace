# Dataset guide

MeetTrace uses English meeting audio and human reference annotations from the **AMI Meeting Corpus**. The delivered models remain Whisper medium/v5 ASR, TCN VAD and ECAPA-TDNN speaker processing. This directory ships a small real example; full recordings, prepared training data and experiment caches are acquired locally.

## Sources and license

- [Official AMI corpus](https://groups.inf.ed.ac.uk/ami/corpus/): approximately 100 hours of multimodal meetings, with distant microphones, headsets, video and annotations.
- [Official download page](https://groups.inf.ed.ac.uk/ami/download/): select meeting IDs and **Array1-01** room audio; obtain [manual annotations 1.6.2](https://groups.inf.ed.ac.uk/ami/AMICorpusAnnotations/ami_public_manual_1.6.2.zip), including words, transcription segments, participant metadata and the original license. The package was relicensed on 10 April 2017; annotation content is unchanged from June 2014.
- [Official Scenario-only partitions](https://groups.inf.ed.ac.uk/ami/corpus/datasets.shtml), [signal documentation](https://groups.inf.ed.ac.uk/ami/corpus/signals.shtml), and [transcription documentation](https://groups.inf.ed.ac.uk/ami/corpus/transcription.shtml).

Attribute **AMI Meeting Corpus, AMI Consortium**, link the corpus and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and identify modifications. AMI states that its signals and transcription are publicly released under this license; the sample below follows that attribution. Preserve the downloaded README and LICENCE.txt locally. Full data is excluded for repository size, download time, reproducible source acquisition and avoiding duplicate audio/caches, rather than a categorical prohibition on redistribution. Even the shared 16 original room recordings occupy 949,237,016 bytes, plus 22,887,865 bytes for the manual ZIP; additional channels/video and derived features substantially increase storage.

## Data used and roles

Keep each complete a/b/c/d meeting series together and check physical participant identities across roles before cropping. Never randomly split windows from the same meeting or series.

| Use | Training | Development / selection | Held-out evaluation |
| --- | --- | --- | --- |
| Shared B/C preparation, also A's initial subset | ES2002, ES2005: 8 meetings | ES2011: 4 meetings | ES2004: 4 test meetings |
| A expanded ASR training | ES2002, ES2005, ES2006, ES2007, IS1000, IS1001, TS3005, TS3008: 32 meetings | IS1008: 4 selection meetings; TS3004: 4 audit meetings | ES2011 retained separately for compatibility regression; ES2004 remains the shared held-out test |

The shared subset totals **16 meetings / 8.24 hours** (29,663.4749375 actual PCM seconds). A's expanded **training** set totals **32 meetings / 17.02 hours** (61,276.28025 seconds), partitioned into 2,084 candidate windows and **2,012 supervised windows**; 72 unknown/unsupervised windows are excluded, not labeled as silence. IS1008 contributes 1.5944 hours and TS3004 2.5867 hours, outside that 17.02-hour training total. Selection chooses parameters; audit provides a separately held confirmation. ES2011 regression is not an independent new evaluation. These roles and actual sizes come from the retained local expansion manifest, frozen preparation protocol and final-data-statistics.json; candidate metadata duration estimates must not replace actual decoded durations.

## Recreate the supported shared subset

From the MeetTrace repository root, activate the environment and install the dependencies documented in [SystemCode/data](../SystemCode/data/README.md), then run:

```bash
python SystemCode/data/run.py plan
python SystemCode/data/run.py download
python SystemCode/data/run.py prepare
python SystemCode/data/run.py validate
```

This CLI supports the frozen **16-meeting shared subset**, not the expanded 32-meeting ASR selection. Its tracked [manifest](../SystemCode/data/ami.selected.json) fixes official HTTPS URLs, sizes and locally observed SHA256 checksums. Only `download` accesses the network; other steps require complete local sources. An optional `--dataset-root Dataset/another-run` selects a fresh repository-relative directory. Never overwrite a conflicting cache: investigate or use a new directory. [Shared audit statistics](../SystemCode/data/ami.audit.summary.json) are tracked without the full corpus.

Preparation must:

1. Decode the complete selected channel to **16 kHz mono PCM16** and validate actual frame count/duration, source hashes and annotation provenance. Preserve the original timeline; do not pad/truncate to nominal meeting metadata.
2. Parse NXT word and segment IDs/references, retaining raw attributes and source IDs. Reject broken links, duplicate IDs, out-of-range or invalid lexical timestamps. Preserve missing/invalid nonlexical times explicitly and exclude them from usable reference intervals; do not interpolate labels or invent text.
3. Build lexical text from original word events. Preserve fillers, repetitions and contractions; keep punctuation/nonlexical events separately. Transcription words were manually reviewed, but word times derive from upstream forced alignment. Transcriber segment boundaries have different provenance.
4. Keep simultaneous speakers as overlapping intervals. Speaker reference uses segments containing lexical speech; VAD reference is their union across speakers, including pauses within segments. These labels are references, not model predictions or exact phoneme boundaries.
5. Inherit the meeting split for every task crop. Use per-meeting metadata to map A/B/C/D to physical participants for leakage checks; agents are not stable global identities. Store sample coordinates and restore `original_sec = crop_sec + crop_start_sec` after inference. End-to-end inference receives audio only, without reference speaker counts, identities or intervals.

## Expanded A data: manual reconstruction boundary

The shipped shared CLI deliberately enforces four fixed series. The expanded ASR preparation scripts and complete experiment records remain local under `local-research/asr-expansion-v3/`; they are not a public one-command pipeline. To reconstruct the expanded data, download the additional series and selection/audit recordings from the same official channel and manual ZIP, preserve source checksums, and implement the same provenance, actual-duration and cross-role participant checks above in a separate local root. Keep ES2004 out of training and parameter selection.

For ASR, partition training PCM with the frozen word-safe policy: aim for 30 seconds; if a lexical word crosses that boundary, select the latest all-speaker safe endpoint between 15 and 30 seconds. Fail if none exists. Preserve full candidate PCM coverage, chronological ordering and exact-once lexical IDs; join unchanged lexical text with spaces. Retain overlap and do not remove gaps inside supervised windows. Exclude unknown/unsupervised windows with an explicit reason and duration audit; never infer silence from absent lexical labels. Check annotation special events and decoder token limits without silent truncation. Build VAD labels and speaker crops separately from shared references with the same series split. Matching these data totals alone does not reproduce model training results.

## Actual training and deployment directories

These are the main local paths used during training and final deployment. Only `README.md` and the three files in `sample/` are tracked by Git; all other paths below stay local. Intermediate experiment versions are omitted, and some old weights and caches have since been cleaned up.

```text
Dataset/
  README.md                                Data sources and preparation instructions
  raw/                                     Original shared AMI audio, XML and license
  prepared/ami-selected-v1/                 Normalized audio, references and indexes for 16 meetings
  runs/                                    Shared preparation/evaluation records
    whisper-finetune/                       Early Whisper small training runs
  local-research/
    asr-expansion-v3/                       Expanded ASR sources, label audits and window manifests
      training/prepared-v1/                Expanded ASR training plan and feature cache
    whisper-medium-v1/
      assets/                              Base-model acquisition and checksum records
      prepared-v4/                         Final medium training plan; verified feature-cache reuse
      full-v1/                             Medium fine-tuning logs and checkpoint records
        candidate-step-000252/              Selected fine-tuned medium weights
      evaluation/                          Medium evaluation outputs and metrics
  checkpoints/                             Downloaded pretrained models and B/C model assets
  bundles/medium-hf-v1/                     Deployment bundle: selected medium, Robust-Libri and tokenizers
  cache/                                   Download and package caches
  runtime/                                 Application database and uploaded/prepared meeting audio
  sample/                                  Submission example, added after training
    meeting.wav
    reference.json
    provenance.json
```

The `full-v1/candidate-step-000252/` checkpoint is the selected training output. `bundles/medium-hf-v1/` packages it with alignment assets for the running system and is acquired from the pinned [Hugging Face release](../SystemCode/models/inference/README.md). Inference uses this bundle, not the training directories.

## Submission sample only

`sample/` was added **after training** to demonstrate the audio/annotation format and playback. It was not used as a separate training, validation or test set. Medium fine-tuning used the full prepared **32-meeting training set**, not these sample files.

[meeting.wav](sample/meeting.wav) is a 25-second, 16 kHz mono PCM16 excerpt from training meeting ES2002a, Array1-01, original interval **[77.3, 102.3)** seconds. [reference.json](sample/reference.json) preserves 56 original lexical words, speaker agents, source coordinates and overlap. [provenance.json](sample/provenance.json) records attribution, license, source URLs, transformations and checksums. Full data or model downloads are not needed to inspect the sample.
