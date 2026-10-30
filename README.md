# MeetTrace

Current default: frozen whole-audio medium/v5 ASR plus global CTC. An explicit HTTP model mode connects the selected TCN VAD, ASR/alignment and B speaker/word-merge services through a persistent queue and bounded worker process. The default server still prepares audio and waits at queued/vad. Summary generation remains disabled until separately configured. The A turn/segment candidate is local work and is not selected by this integration. See [processing routes, invocation prerequisites and validation limits](Miscellaneous/A_PROCESSING_ROUTES.md)。

Real summary configuration and HTTP workers are available through a separate `--summary-services` opt-in, including summary-only retry for existing transcripts. Startup readiness checks local configuration without contacting a provider. OpenAI `gpt-6-luna` with explicit reasoning `none` completed the full 1113.845375-second ES2011a meeting on the user's existing backend. All 19 summary items had legal references and matching versions; review found minor scope/modality strengthening, one locally incomplete citation, broad evidence ranges and verbosity. This does not establish comprehensive summary quality. See the [summary guide](SystemCode/backend/meettrace_backend/summary/README.md) for credentials, bounds and failure behavior.

MeetTrace aims to turn uploaded English meeting recordings into a speaker-labelled transcript and a summary linked to the original audio. Public contracts, one FastAPI backend, SQLite/file/version persistence and HTTP upload/query are implemented. A dedicated audio runner validates and decodes recordings into 16 kHz mono PCM16 WAV. The explicit model mode continues through the real transcription services; without a summary service it preserves the transcript and reports partial success. See the [backend guide](SystemCode/backend/README.md) for dependencies, model preflight, startup and validation limits.

For a fresh model installation, first install the official cu128 Torch and torchaudio 2.10.0 wheels, then install `SystemCode/backend/requirements-models.txt`; follow the [installation guide](ProjectReport/INSTALLATION_AND_USER_GUIDE.md#explicit-real-model-and-summary-mode). Explicit model startup downloads the missing A bundle automatically; publisher-only `export` is unnecessary. Anonymous download was verified for the public A bundle and B pretrained snapshot. B fine-tuned weights require repository access to the private GitHub Release; authorized acquisition was verified. Follow the fixed release/snapshot paths in the speaker guide. C's selected TCN weights are included in the clone.

Local real-GPU HTTP functional acceptance passed on 28 October: one full ES2011a meeting (1113.845375 seconds), short speech and silence, including export/playback, active and queued cancellation, and checkpoint recovery after restart. A fresh clone with a new Windows/Python 3.12 venv passed dependency installation, anonymous acquisition of the public A bundle and B pretrained snapshot and authorized acquisition of B private fine-tuned weights, a 67.84-second speech sample and 2-second silence, export, audio Range206 and persistence after restart. The full meeting's transcript segments and speakers matched the frozen whole-audio control. These same-machine checks do not establish cross-platform acceptance or a quality benchmark; detailed receipts remain local.

The default A inference bundle is `Dataset/bundles/medium-hf-v1`. The bundle is published at [Mizhiwu306/prs-meettrace-whisper-medium](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium), pinned to commit `d287824cdc743418f36a47d96e4025202950f644`; upload and anonymous remote file verification are complete. Anonymous cold download and subsequent offline reuse are verified: all 21 bundle files were acquired and all 20 asset hashes matched the source. A short-audio real-GPU ASR + CTC check also passed with unchanged model/policy hashes; these functional checks do not establish an accuracy improvement. Use a code version containing the download implementation and matching release configuration; older checkouts may lack this behavior. Explicit model startup, `Assembly` and CLI `infer` download the complete approximately 4.3 GB bundle only when this directory is absent, using the public Hugging Face repository and immutable commit pinned in `SystemCode/config/inference-release.json`. Existing valid bundles work offline; invalid bundles fail without replacement. Ordinary backend startup and health checks do not download. B/C assets retain their existing delivery process. See the [inference guide](SystemCode/models/inference/README.md); restart the backend after updating code.

Private repository: [HUERJI-code/PRS-MeetTrace](https://github.com/HUERJI-code/PRS-MeetTrace).

## SECTION 1 PROJECT TITLE

**MeetTrace: Speaker-labelled Meeting Transcription and Traceable Summaries**

Pattern Recognition Systems Practice Module. Team size: three. Final submission: **31 October 2026**, according to the [course briefing](Miscellaneous/requirements/PRS-Practice-Module-7.0-FT.pdf). Group number and student details remain to be filled from the confirmed roster.


## SECTION 2 EXECUTIVE SUMMARY

The planned workflow is audio upload → VAD → ASR and speaker analysis → word-level alignment and attribution → transcript → source-linked summary → review, playback and export. Shared data preparation now freezes a scenario-only AMI development subset: ES2002/ES2005 for train, ES2011 for development and ES2004 for test, retaining every a/b/c/d meeting and using Array1-01 distant microphone audio. All 16 recordings and shared reference labels were prepared locally; see the [data guide](SystemCode/data/README.md) for source hashes, label semantics, audit and offline CLI. This is not a full benchmark or a model-training result.

| Member | Model responsibility | Other work |
| --- | --- | --- |
| A, project initiator | Fine-tune Whisper medium; evaluate WER | Shared data, alignment, backend and integration |
| B | Fine-tune ECAPA-TDNN; evaluate DER and speaker count | Clustering, word-level speaker attribution, React, playback, export and user guide |
| C | Train lightweight VAD; evaluate Precision, Recall and F1 | VAD, summary service and source validation |

## SECTION 3 CREDITS AND CONTRIBUTIONS

Names and student IDs will be entered when the roster is confirmed. Each member supplies their own training, inference, baseline comparison, tests and report section. Contributions describe completed work. See [the full allocation](Miscellaneous/TEAM_WORK_ALLOCATION.md).

## SECTION 4 VIDEO

Submit one final **10–15 minute** presentation video covering the working system, methods and evaluation. Each member explains their model and results. See [Video/README.md](Video/README.md).

## SECTION 5 USER AND DEVELOPER GUIDE

Read [AGENTS.md](AGENTS.md), [project scope](Miscellaneous/PROJECT_SCOPE.md), [allocation](Miscellaneous/TEAM_WORK_ALLOCATION.md) and [GitHub workflow](Miscellaneous/GITHUB_WORKFLOW.md) first.

```text
MeetTrace/
  .github/                 CI workflows, checks, regression tests and PR template
  AGENTS.md                Shared project and agent instructions
  Dataset/                 Local audio, labels, checkpoints and runtime files; ignored by Git
  SystemCode/
    config/                Shared example configuration
    data/                  Dataset preparation code and manifests
    backend/               One FastAPI service, owned and integrated by A
    frontend/              React interface, owned by B
    models/inference/      Portable selected-model bundle, ASR/alignment services and CLI
    models/asr/            Whisper, owned by A
    models/speaker/        ECAPA-TDNN, owned by B
    models/vad/            VAD, owned by C
    tests/                 Application tests, added with implementation
  ProjectReport/           Report outline, proposal, first presentation and figures
  Video/                   Final presentation instructions
  Miscellaneous/           Scope, allocation, contracts, development plan and course briefing
```

The scaffold checks require only Python 3.11+ and Git:

```bash
python -m unittest discover -s .github/scripts -p "test_*.py" -v
python .github/scripts/check_repository.py
```

GitHub CI uses Python **3.11**, Node **22** and **npm**. It automatically enables Python tests or frontend lint/tests/build when implementation appears. The backend foundation starts locally using the command below after activating a project virtual environment. See [backend setup](SystemCode/backend/README.md) for environment creation, settings and tests.

```bash
python -m pip install -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py
```

The default address is `127.0.0.1:8000`. The default command prepares audio and leaves it at queued/vad. Explicit model mode and its asset preflight are described in the backend guide. Health 1.2.0 reports transcription readiness in `processing_ready`; summary availability is a separate capability. `/docs` and `/openapi.json` expose the actual routes, including model-task cancellation. Runtime SQLite, recordings and model assets stay in ignored local storage.

## SECTION 6 REPORT

Use [the report outline](ProjectReport/REPORT_OUTLINE.md). The [proposal](ProjectReport/Proposal/README.md) and [first presentation](ProjectReport/Presentations/README.md) are included as project references. Each member separately completes the required 1–2 page individual reflection and Peer Review.

## SECTION 7 COLLABORATION MATERIALS

- [Project scope](Miscellaneous/PROJECT_SCOPE.md)
- [Team allocation and interface agreement](Miscellaneous/TEAM_WORK_ALLOCATION.md)
- [GitHub branches, PRs and CI](Miscellaneous/GITHUB_WORKFLOW.md)
- [Public contracts and HTTP plans](Miscellaneous/API_CONTRACT.md)
- [Implementation plan](Miscellaneous/IMPLEMENTATION_PLAN.md)
- [Submission checklist](Miscellaneous/SUBMISSION_CHECKLIST.md)
- [Course coverage](ProjectReport/COURSE_MAPPING.md)
- [Sources and scaffold adaptation](Miscellaneous/TEMPLATE_SOURCE.md)

Routine development follows feature branch → English PR → CI → automatic squash merge → main CI. Drafts, stale branches, failed checks and changes to `.github/` are excluded from automatic merging. Automation changes are checked and merged by the agent after successful CI under the project owner's standing authorization.


Model-improvement experiments, their dedicated tests and per-run reports stay local and are excluded from GitHub. The repository retains application/inference code, regression tests and operating instructions. See the [inference guide](SystemCode/models/inference/README.md) for the selected model bundle and service interfaces. The final report will be written after integration using the retained local research records.
