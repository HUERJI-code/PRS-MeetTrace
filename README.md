# MeetTrace

Current default: published whole-audio medium/v5 ASR plus global CTC. B/C independent modules are delivered; HTTP integration remains pending. The A turn/segment candidate exists only in A’s existing local implementation workspace and is not included in a normal clone. 参见[处理路线、调用前提与验证边界](Miscellaneous/A_PROCESSING_ROUTES.md)。

MeetTrace aims to turn uploaded English meeting recordings into a speaker-labelled transcript and a summary linked to the original audio. Public contracts, one FastAPI backend, SQLite/file/version persistence and HTTP upload/query are implemented. A dedicated audio runner now validates and decodes recordings into 16 kHz mono PCM16 WAV; successful jobs wait for VAD. Independent ASR/alignment, speaker/merge, VAD and summary service modules are delivered; their complete HTTP model lifecycle remains pending. See the [backend guide](SystemCode/backend/README.md) for supported containers, pinned bundled decoder dependencies and local startup.

Private repository: [HUERJI-code/PRS-MeetTrace](https://github.com/HUERJI-code/PRS-MeetTrace).

## SECTION 1 PROJECT TITLE

**MeetTrace: Speaker-labelled Meeting Transcription and Traceable Summaries**

Pattern Recognition Systems Practice Module. Team size: three. Final submission: **31 October 2026**, according to the [course briefing](Miscellaneous/requirements/PRS-Practice-Module-7.0-FT.pdf). Group number and student details remain to be filled from the confirmed roster.


## SECTION 2 EXECUTIVE SUMMARY

The planned workflow is audio upload → VAD → ASR and speaker analysis → word-level alignment and attribution → transcript → source-linked summary → review, playback and export. Shared data preparation now freezes a scenario-only AMI development subset: ES2002/ES2005 for train, ES2011 for development and ES2004 for test, retaining every a/b/c/d meeting and using Array1-01 distant microphone audio. All 16 recordings and shared reference labels were prepared locally; see the [data guide](SystemCode/data/README.md) for source hashes, label semantics, audit and offline CLI. This is not a full benchmark or a model-training result.

| Member | Model responsibility | Other work |
| --- | --- | --- |
| A, project initiator | Fine-tune Whisper medium; evaluate WER | Shared data, alignment, backend and integration |
| B | Fine-tune ECAPA-TDNN; evaluate DER and speaker count | Clustering, word-level speaker attribution, React, playback and export |
| C | Train lightweight VAD; evaluate Precision, Recall and F1 | VAD, summary service, source validation and user guide |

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

The default address is `127.0.0.1:8000`. `/api/v1/health` reports the backend ready and processing capabilities not implemented; `/docs` and `/openapi.json` expose actual upload/query routes. The dedicated runner decodes uploaded audio; successful records then wait at queued/vad for the later model pipeline. The application lifespan initializes ignored local SQLite/file storage. Database and decoder health are checked; model and summary processing remain unconnected to the normal HTTP runner.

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
