# MeetTrace

Speaker-labelled meeting transcription, source-linked summaries and audio playback.

## 1. Project

**Pattern Recognition Systems Practice Module, Group 7.** MeetTrace helps users review English meeting recordings, find decisions and follow up on tasks.

## 2. What the system does

Upload a recording to obtain a transcript with speaker labels, key points, decisions and action items. Filter the transcript by speaker, hover over text to see its timing, and click transcript or summary text to replay the relevant audio. Download a readable transcript and complete summary.

The delivered processing order is audio normalization → TCN VAD → fine-tuned Whisper medium → Robust-Libri word alignment → ECAPA-TDNN speaker embeddings and clustering → speaker-labelled transcript → GPT summary. Speaker analysis uses audio and VAD intervals, not Whisper text. Its results are combined with aligned words afterward. The models currently execute sequentially. The local turn/segment experiment is not the released default.

## 3. Members and contributions

| Member | Student ID | Contribution |
| --- | --- | --- |
| Hu Erji | A0305480L | Whisper fine-tuning, shared data, alignment, backend, integration and evaluation |
| Yan GuanTing | A0305485B | ECAPA-TDNN, clustering, speaker attribution, frontend, playback, export and user guide |
| Wu TaoYi | A0356972M | VAD training/inference, summary generation and source validation |

The submission roster is in [members.txt](members.txt).

## 4. Presentation and demonstration

- [Initial presentation](ProjectReport/Presentations/MeetTrace_First_Presentation_15min_v6.pptx)
- [Final presentation](ProjectReport/Presentations/MeetTrace-Group7-Final-Presentation.pptx)
- [Video delivery status](Video/README.md): the final 10–15 minute recording still needs to be added to the submission package.

## 5. Run the system

Follow the [installation and user guide](ProjectReport/INSTALLATION_AND_USER_GUIDE.md) for the Python environment, CUDA/PyTorch dependencies, speaker assets and summary API configuration. Then start both services from the repository root:

```bash
python SystemCode/backend/run.py --model-services --summary-services
```

```bash
cd SystemCode/frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`; API documentation is at `http://127.0.0.1:8000/docs`. Configure the summary key only in the backend process or IDE run configuration. Without `--model-services`, the backend prepares audio and waits for model processing. Without configured summaries, a completed transcript remains available.

The missing A model bundle downloads automatically from the pinned [Hugging Face release](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium), approximately 4.3 GB. The frontend shows download progress while processing is unavailable. Valid local assets are reused offline. B's fine-tuned weights require access to the repository Release; [speaker setup](SystemCode/models/speaker/README.md) provides the exact paths and hashes. C's selected TCN weights are included.

```text
MeetTrace/
  members.txt       Group roster and responsibilities
  Dataset/          Data guide and licensed examples in the actual training folders
  SystemCode/       Application, models, configuration and tests
  ProjectReport/    Final report, user guide, proposal and both slide decks
  Video/            Final video delivery information
  Miscellaneous/    API contract, Git workflow and submission checklist
  .github/          CI and merge automation
```

See the [Dataset guide](Dataset/README.md) for the AMI sources, data roles, processing commands and sample. Full data, downloaded weights, application storage and experiments stay local. A fresh clone does not need the full training corpus to process a user's recording.

## 6. Report

- [Final group report](ProjectReport/PRS-Group7-MeetTrace-Final-Report.docx): tools, system/models, performance, findings and discussion.
- [Original proposal](ProjectReport/Proposal/MeetTrace_ProjectProposal_English.docx).

Individual reports are submitted separately and remain outside this repository.

## 7. Development and submission

- [System code and validation](SystemCode/README.md)
- [API contract](Miscellaneous/API_CONTRACT.md)
- [GitHub workflow](Miscellaneous/GITHUB_WORKFLOW.md)
- [Final submission checklist](Miscellaneous/SUBMISSION_CHECKLIST.md)

The folder layout follows the team's [RoadGuard MRP project](https://github.com/HUERJI-code/IRS-PM-2026-08-17-AIS08FT-GRP-Group37-RoadGuard). Historical planning documents are available through Git history; this checkout keeps the operating guides and deliverables.
