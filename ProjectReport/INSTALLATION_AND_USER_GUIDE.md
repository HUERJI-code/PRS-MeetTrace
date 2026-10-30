# MeetTrace installation and user guide

## First-run model download

With `--model-services`, a missing local Whisper medium/alignment bundle downloads automatically. The Meetings page and a meeting waiting for models show the actual downloaded size, total size and percentage. The message explains why recordings cannot be processed yet. Download is followed by model verification and runtime loading; queued recordings start when the services are ready. A valid local bundle is reused offline.

A `failed` message means the server needs attention: check connectivity, model assets and runtime dependencies, then restart the backend and reload the page. A `disabled` message means the backend was started without model services. The automatic download covers A's bundle; follow the speaker instructions for B's assets. After pulling this update, restart the backend to load `/api/v1/model-status`.


Model entry points comprise the released default CLI and A's local turn/segment candidate. The candidate can only run in A's existing local implementation workspace; ordinary clones do not contain that code. Dataset output does not automatically appear on the website. See [processing routes, prerequisites and validation limits](../Miscellaneous/A_PROCESSING_ROUTES.md).

Updated: 2026-10-28. Maintainer: B (transferred from C on 2026-10-27; B also owns the website and export). This guide describes the current development version and does not establish complete system acceptance.

## Currently available features

The website provides upload, meeting lists, processing progress, turn-based transcripts and playback, speaker filters, review markers, summary source navigation, summary retry and TXT/JSON export. Ordinary uploads still stop at queued/vad after audio preparation; `processing_ready=false` in ordinary mode means model processing is disabled, and waiting will not generate a transcript. Explicit mock data can be used for interface integration checks and must retain the Mock labels.

Delivery status on 2026-10-28: explicit `--model-services` connects real TCN VAD, frozen medium/v5 whole-audio ASR/global CTC and B speaker/word-level merge; separate `--summary-services` connects real summaries and retry. A fresh clone in a new Windows/Python 3.12 venv on the same machine passed dependency installation, anonymous acquisition of A's public bundle and B's public pretrained snapshot, authorized acquisition of B's private Release fine-tuned weights (repository access required; C is included in the repository), 67.84-second speech and 2-second silence, export, original-audio Range206 and persistent queries after restart. This is not cross-platform acceptance. The user's original backend completed a real `gpt-6-luna` / reasoning `none` summary of the 1113.845375-second ES2011a meeting; all 19 reference IDs/versions were legal. Minor modality/scope strengthening, one locally incomplete citation, broad evidence and verbosity remain; comprehensive summary quality has not passed. Ordinary startup still only prepares audio and stops at queued/vad. These functional checks do not replace quantitative system evaluation; DER remains unaccepted because the original scorer is unavailable. The local turn/segment candidate is outside this release.

## Installation and startup

Run from the repository root. The backend supports Windows/Linux, with Python 3.11 as the project baseline. The frontend uses Node 22.12+ and npm (CI uses Node 22). The audio worker currently does not support macOS; do not claim that the complete upload workflow passed on that platform.

```bash
python -m venv .venv
```

Activate on Linux: `source .venv/bin/activate`; Windows PowerShell: `.\.venv\Scripts\Activate.ps1`. Then run:

```bash
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py --port 8000
```

Open `http://127.0.0.1:8000/api/v1/health` to check backend status. `backend=ready` does not mean processing models are ready. API documentation is at `http://127.0.0.1:8000/docs`.

In another terminal, run from the repository root:

```bash
cd SystemCode/frontend
npm ci
npm run dev
```

Visit `http://localhost:5173`. By default the frontend proxies `/api` to `http://127.0.0.1:8000`; when changing the backend port, set `MEETTRACE_BACKEND_URL` in the environment used to start the frontend.

The database and audio default to local `Dataset/runtime/`; do not commit them to Git. The service binds its database and file directory as a pair; do not move only one. Configuration does not automatically read `.env`; see the [backend README](../SystemCode/backend/README.md) for paths, recovery and environment details.

## Explicit real model and summary mode

Use a code version containing the current implementation and pinned release configuration. Install complete model dependencies in an activated, separate venv:

```bash
python -m pip install torch==2.10.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements-models.txt
python -m pip check
```

A usable CUDA:0 is required. The CI baseline is Python 3.11; local model validation used Python 3.12. At explicit model startup, if A's default bundle directory is absent, approximately 4.3 GB is downloaded and verified from the pinned [public Hugging Face repository](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium). Valid local bundles are reused offline. New users need not run the publisher's `export`. Follow the [speaker installation guide](../SystemCode/models/speaker/README.md) to obtain B's private GitHub Release fine-tuned weights (repository access required; authorized acquisition was verified) and public HF snapshot (anonymous download available). C's `SystemCode/models/vad/candidates/tcn.npz` is included in the repository. Each asset is checked against its lock. Ordinary startup and health do not download models.

Configure dependencies and model paths using the [backend guide](../SystemCode/backend/README.md). Configure the provider and key only in the server environment using the [summary guide](../SystemCode/backend/meettrace_backend/summary/README.md). Configuration does not automatically read `.env`; do not put keys in commands or the repository. Explicitly enable real mode:

```bash
python SystemCode/backend/run.py --port 8000 --model-services --summary-services
```

For transcription only, omit `--summary-services`. Summary retry for existing transcripts can enable only `--summary-services`. Actual summary generation or retry may incur charges; startup does not contact the provider. Check transcription and summary readiness separately in health. Limited local checks do not replace complete acceptance on the target device. The mock demo and existing annotated screenshots below illustrate the interface only.

## Explicit mock demo

On a supported backend platform with an activated environment, create a mock meeting from the repository root:

```bash
python SystemCode/backend/run_pipeline_demo.py create --scenario success
```

Stop the ordinary backend and start it using the demo directories. Linux:

```bash
export MEETTRACE_DATABASE_PATH=Dataset/demo/meettrace.sqlite3
export MEETTRACE_STORAGE_PATH=Dataset/demo/meetings
python SystemCode/backend/run.py --port 8000 --demo-services
```

Windows PowerShell:

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
python SystemCode/backend/run.py --port 8000 --demo-services
```

`--demo-services` explicitly supplies mock summary retry. Other demo scenarios are `silence`, `processing-failure` and `summary-failure`. They check states and the interface, not model accuracy; ordinary uploads do not thereby become a real model workflow. Relative `--database`/`--storage` paths resolve from the repository root. Close the terminal after the demo to avoid carrying its environment variables into the ordinary service.

## Using the website

> Screenshot note: except for upload and waiting pages, the screenshots use real audio from AMI dev meetings ES2011a/ES2011b, with speech intervals and speakers from C's TCN VAD and B's fine-tuned speaker model, but **words come from AMI human reference text rather than ASR**. Summary items were generated by an interface example script. Screenshots retain an older interface; follow the current instructions here for buttons, summary sources and export. They do not demonstrate recognition or summary quality. The `[WALKTHROUGH]` meeting title marks this distinction.

### 1. Upload a recording

Under **Upload a recording** on Meetings, drag in or click to select an English WAV, FLAC, MP3 or M4A file. Optionally enter a Title (defaults to the filename), then click **Upload**. Limits are 200 MiB and 60 minutes; 1–2 channels and 8–96 kHz are supported. Upload progress reflects bytes actually sent by the browser. Sending is not processing completion; the backend checks audio validity during decoding.

The yellow banner "Speech processing is not connected on this server yet" means real model processing is disabled or not ready on this server. In ordinary mode, recordings wait in the queue after decoding. Enable model mode as described above and check health for real processing.

![Meeting list and upload](images/user-guide/01-meetings.png)

### 2. Check processing status

Click a record in **Recent meetings** to open its page. It remains available in the list after refreshing or reopening the browser. The processing card shows stages (Upload → Audio preparation → Speech detection → Speech recognition → Word alignment → Speaker analysis → Transcript merge → Summary), updating automatically while active without invented percentages. A failed stage turns red and its reason appears at the top.

Ordinary mode stops at Speech detection (queued/vad) with a blue explanation. Processing continues only when model mode is enabled and dependencies are ready. Model preparation or a real queue wait may also show queued/vad; interpret it alongside health and the current task state. The Recording card shows duration, file, format and source audio parameters.

![Waiting for model processing](images/user-guide/02-waiting.png)

### 3. Read transcripts and play audio

Once a transcript exists, the main column shows the summary, player and transcript; processing status and recording information move to the right.

![Meeting page overview](images/user-guide/03-meeting.png)

- **Turns**: adjacent continuous speech from one speaker is grouped into a turn, displayed as short passages using existing punctuation and reading length. No punctuation, source text or new sentence-level timing is added. The left-hand time is the turn start. Speaker labels (Speaker 1, Speaker 2…) apply only within this recording and are not real names; colors match across the transcript, player timeline and summary sources.
- **Playback**: click the left-hand time to play from the passage start; click a short passage to play from its original source segment start (or Tab to focus, then Enter/Space). Hover for exact source start/end times and review information. Multiple display slices of one source retain its original ID and complete timing; they are not precise sentence alignments. Selecting text by dragging does not seek. Text with unreliable timing shares the previous reliable segment's playback start in original transcript order; consecutive failures do not create new times. Filters do not change that start, original speaker rows or passage splitting.
- **Player**: stays at the top while scrolling. Its timeline is colored by speaker; click or drag to seek. With the timeline focused, arrow keys move 5 seconds, PageUp/PageDown move 30 seconds and Home/End jump to the beginning/end.
- **Follow**: the current sentence is highlighted in its speaker color during playback, with a color bar beside the paragraph. **Follow playback** automatically scrolls to the playing position; click again to disable it.

![Turn-based transcript and review markers](images/user-guide/04-transcript.png)

### 4. Review markers

Uncertain results remain visible. Review hints applying to a whole turn appear as badges beside the speaker; hints affecting only some reliably timed passages appear as dashed underlines beneath those words, with reasons on hover. Text with unreliable timing has no dashed underline, but hovering still exposes speaker, overlap and other review reasons.

| Marker | Meaning | Suggested action |
| --- | --- | --- |
| Check speaker (amber) | Speaker attribution is uncertain or unknown | Listen to confirm who is speaking |
| Unknown speaker (gray speaker) | This passage has no reliable speaker | Listen to confirm |
| Uncertain | Speaker confidence is low without a review requirement | Listen if in doubt |
| Overlap (blue) | Several people speak at once; text may be assigned to only one | Listen for the other, masked speaker |
| No timing | These words have no reliable timing | If a preceding reliable passage exists, approximate playback starts there, as explained on hover. No playback is available at the beginning without a preceding start |
| Needs review | Review is needed for another reason, such as approximate timing | Listen to check text and speaker |

### 5. Filter

- Click speaker labels to show their speech; multiple selections are allowed. **All speakers** restores all. The time beside each label is that speaker's total speech duration.
- **Needs review** lists only passages requiring review or lacking timing, with a count; it combines with speaker filters. Filtered sentences usually appear separately with reasons directly in badges. Filtering never joins originally nonadjacent sentences.
- Hidden speakers' blocks fade on the player timeline.

![Review-only filter](images/user-guide/05-needs-review.png)

### 6. Summaries and sources

The summary card lists **Key points**, **Decisions** and **Action items**. Owner and Due appear only when known; real names are not filled automatically. Click summary text to play its cited original audio (also Tab then Enter/Space). The system chooses the earliest playable start among that item's sources, scrolls to and marks the cited transcript. Untimed references use approximate playback from the previous reliable passage, explained on hover. Filters hiding a source are cleared first. The current interface has no individual source-time buttons. Without reliable timing or an available preceding start, text is disabled with “No timed source available.”; unavailable audio shows “Recording unavailable.” References do not prove a conclusion correct; verify important decisions against the source.

Mock summary in the card's top-right corner (Mock transcript for transcripts) indicates simulated results.

### 7. Summary failure and retry

If the summary fails, the meeting becomes Partial success; its transcript remains readable, playable and exportable. Click **Retry summary** to regenerate. After a transcript update, the old summary becomes stale, **Regenerate summary** appears and old references disappear. A server without a summary service shows "Summary generation is not connected on this server yet.".

![Transcript remains available after summary failure](images/user-guide/06-summary-failed.png)

### 8. Export

In the right-hand **Export** card choose **Text** or **JSON**, then **Download**. Both contain speaker labels and speech text plus the complete current available summary (key points, decisions and action items, retaining owner/due when present). They exclude times, source references, IDs, versions and model information. Adjacent segments from the same known speaker merge; unknown speakers remain Unknown speaker. A completed current summary is included automatically without an Include summary switch. If it failed, is stale or unfinished, the interface states that only the transcript is exported; old summaries are excluded. Refresh and export again after a version conflict. If the old format is unsupported, update and restart the backend.

![Export card](images/user-guide/07-export.png)

### 9. Mobile and narrow screens

On narrow screens the page becomes one column, with recording information and export below the entire transcript. Click **Export** beside the title to jump to the export card. The player still stays at the top.

![Mobile layout](images/user-guide/08-mobile.png)

The website automatically follows system dark mode. Reduced-motion settings disable animation and smooth scrolling.

## Common issues

| Symptom | Action |
| --- | --- |
| Page cannot connect to the backend | Check the backend process, health and frontend proxy port |
| Upload is disabled or selecting a file produces an error | Check format (WAV/FLAC/MP3/M4A) and size (≤200 MiB); failed frontend prechecks prevent upload |
| Audio preparation fails after upload | Check duration (≤60 minutes), channels (1–2) and file integrity; keep the displayed request_id for troubleshooting |
| Stuck at queued/vad (Speech detection) | Ordinary mode does not run inference; check `--model-services` or `MEETTRACE_MODEL_SERVICES=true`, model preparation and health. Model mode may also be waiting in the queue |
| Clicking a sentence does not play | It has No timing and no preceding reliable playback start, or the recording cannot play (the player shows "The recording cannot be played.") |
| Speaker labels seem wrong | Labels come from clustering and apply only within this recording; Check speaker/Overlap passages especially need listening |
| Summary retry says the service is disconnected | Configure the provider and server key as described in the summary guide, explicitly enable `--summary-services` or `MEETTRACE_SUMMARY_SERVICES=true`, check summary health and retry |
| Mock transcript / Mock summary appears | You are viewing simulated results, not accuracy evidence |
| Summary disagrees with the source | Check sources, retain the incorrect item and version and record it in the human evaluation sheet |
| Cannot find export on mobile | Click Export beside the title |

Summary keys are managed only by the server. See the [summary service guide](../SystemCode/backend/meettrace_backend/summary/README.md) for variables, standalone invocation and budgets; the [VAD guide](../SystemCode/models/vad/README.md) for weights and service handoff; and the [speaker model guide](../SystemCode/models/speaker/README.md) for speaker models and acquisition.

## Validation limits

On 2026-10-28 the frontend passed 111 automated tests, TypeScript checks, Vite build, ESLint and contract checks. These do not replace model accuracy, summary semantics or target-environment browser acceptance.

On 2026-10-27 frontend lint, 94 automated tests and build passed. B checked local walkthrough data in headless Edge on Windows (1440 px, 390 px and dark mode), covering upload waiting, transcript playback, filters, summary sources, summary failure and export. Words in those data came from AMI references; this does not establish real ASR, real summaries or full Linux workflow acceptance.

After dependency maintenance on 2026-10-28, `npm audit` retained two moderate React Router advisories and no high/critical findings. The app uses declarative BrowserRouter without SSR/hydration and fixed internal navigation paths. A matching version does not directly establish exploitability, nor can zero risk be claimed. See the [frontend guide](../SystemCode/frontend/README.md#dependency-maintenance-boundaries) for applicability and later migration limits.

Real model and summary functionality has been checked on multiple short samples. Broad model evaluation, full-meeting human summary quality review, cross-platform installation reproduction and complete screen recording remain unfinished; record them using the [evaluation checklist](../Miscellaneous/C_EVALUATION_PLAN.md).
