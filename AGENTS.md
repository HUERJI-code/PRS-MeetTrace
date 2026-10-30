# MeetTrace project and agent collaboration rules

2026-10-28 delivery status: explicit `--model-services` connects real TCN VAD, frozen medium/v5 whole-audio ASR/global CTC and B speaker/word-level merging; separate `--summary-services` connects real summaries and retries. OpenAI `gpt-6-luna` / reasoning `none` passed functional checks on several short samples. Ordinary startup still only prepares audio and stops at queued/vad. Full-meeting summary semantics, broad quantitative quality evaluation and cross-environment handover still await acceptance; the local turn/segment candidate is outside this release.

Descriptions below with older dates or numbered stages record the implementation limits at that time. Current behavior follows this opening section, the [backend guide](SystemCode/backend/README.md) and [inference guide](SystemCode/models/inference/README.md).

The current algorithm remains frozen medium/v5 whole-audio ASR + global CTC. Explicit HTTP model mode assembles real TCN VAD and B speaker/word-level merging with a persistent queue and terminable workers; ordinary startup remains queued/vad. Without summary configuration, transcripts are preserved and partial_success is reported honestly; no mock or empty summary is generated. In health 1.2.0, processing_ready means transcription readiness; summary is reported separately. A's turn/segment candidate remains only in the existing local workspace and was not selected for this integration; code/offline tests do not establish full real-model acceptance. See the [backend guide](SystemCode/backend/README.md) and [route boundaries](Miscellaneous/A_PROCESSING_ROUTES.md).

Real summaries provide separate explicit `--summary-services`, frozen non-secret configuration, terminable workers and a shared call gate for full processing/retry; HTTP summary retry can run alone for existing transcripts. Disabled by default, startup does not contact providers, and keys come only from the server environment and are never written to files/CLI/database/logs. The user selected OpenAI `gpt-6-luna` with explicit reasoning `none`; limited real summary requests succeeded on this machine using credentials in the user's PyCharm runtime, without the agent reading or recording credential values. Summary generation succeeded on a 105.2-second sample with complete reference coverage for all five key points, but two minor semantic overstatements remain. This does not establish comprehensive semantic acceptance or full-meeting quality; configuration readiness cannot replace quality acceptance. No HF task ran during that earlier summary acceptance; current HF release/acquisition rules follow below. The user authorized reporting from actual integration evidence; the summary prompt fix completed a real full-meeting retest and item-by-item source review. References/versions were valid and transcripts remained consistent, but minor modality strengthening and inference still require human review; this does not establish general semantic quality acceptance.

**2026-10-25 current default decision:** future project ASR uses fine-tuned Whisper medium full/update 252 with frozen v5 bounded decoding controls. See the inference README for the standalone public entry point and default relative paths. Old small configuration, baselines, bundles and historical results stay frozen solely for explicitly identified historical reproduction. B/C integration, the HTTP model lifecycle and processing_ready=false status are unchanged.

Updated: 2026-10-28. Scope: this repository and the coding agents used by its three members. Statements in stages 3–9 about missing HTTP integration are historical implementation boundaries; current entry points follow the opening section and backend guide.

## Project baseline and task scope

- MeetTrace processes uploaded English meeting recordings. Public contracts, FastAPI, SQLite/file/version persistence, upload/query, audio preparation and internal orchestration are implemented; explicit model mode provides real service assembly and the HTTP worker lifecycle. Models are disabled by default. Limited real GPU/HTTP functional acceptance on this machine covered one full meeting, short speech, silence, cancellation and restart recovery; comprehensive model and summary quality evaluation remains outstanding.
- At the start of each task, read this file, [project scope](Miscellaneous/PROJECT_SCOPE.md), [allocation](Miscellaneous/TEAM_WORK_ALLOCATION.md) and the module README; inspect branches and existing changes and preserve others' work.
- Implement only the currently authorized task. Repository initialization does not include starting training, downloading full datasets, calling paid summary services or deploying the system.
- Adopt the role directly when the task makes it clear. Continue authorized implementation, necessary verification and fixes without repeatedly asking for confirmation.
- Root collaboration, commit and CI rules apply to all modules. New user decisions take precedence; synchronize affected documents and configuration.

## Three-member model and directory responsibilities

| Member | Model | Supporting modules |
| --- | --- | --- |
| A: project initiator | `SystemCode/models/asr/` historical training entry; `SystemCode/models/inference/` current fine-tuned Whisper medium default | Shared data, audio preprocessing, alignment, public backend entry points, configuration, database and orchestration |
| B | `SystemCode/models/speaker/`, ECAPA-TDNN fine-tuning | Speaker embeddings, clustering, count estimation and final transcript merging; frontend, export and summary retry interfaces (since 2026-10-21); user guide (since 2026-10-27) |
| C | `SystemCode/models/vad/`, lightweight VAD training | VAD backend service, summary service and source checks |

Each member owns sample preparation, training/fine-tuning, validation, inference, baseline comparison, tests and local experiment records for their model, then contributes final report sections after integration. A maintains shared splits; B/C segments inherit meeting splits. Public interface changes update contracts, examples and caller documentation together; A coordinates public entry points.

## Architecture and data conventions

- One FastAPI backend, one React frontend and shared SQLite storage; internal modules call service functions. API prefix: `/api/v1`.
- IDs are strings; JSON uses `snake_case`. Recording times are seconds from the original audio start, with intervals `[start_sec, end_sec)`. Restore offsets after cropping.
- Speaker labels apply only within the current recording. Preserve unknown values and playback review prompts for uncertain attribution; do not automatically identify real names.
- Transcripts have versions and stable segment IDs; summaries reference segments in the current version. Unknown owners/deadlines are null; obtain playback times from transcript queries.
- Preserve transcripts when summary generation fails and retry summaries separately. Mark mock results explicitly; never silently substitute them for real results.
- The external interface is the [initial design contract](Miscellaneous/API_CONTRACT.md); public DTOs/schemas/examples are provided, with shared time/reference/version validation. After upload 202, a dedicated runner performs real decoding/normalization, stops at queued/vad on success and stores a public audio-stage error on failure. Stage 7 internal orchestration, explicit mock CLI and summary retry are implemented. Standalone pretrained Whisper small ASR and the dev baseline are implemented but not connected to the HTTP lifecycle. HTTP summary retry is registered (409 without a summary service in ordinary startup; only `run.py --demo-services` explicitly connects mock summaries). HTTP JSON/TXT export is implemented. B/C standalone services are delivered, but real models/LLM are not assembled into the ordinary HTTP lifecycle; health.processing_ready=false. Configuration freezes internal 16 kHz mono, uploads with 1–2 channels, 3600 seconds and 200 MiB. AMI freezes a scenario-only development subset: train ES2002/ES2005, dev ES2011, test ES2004, retaining a/b/c/d and using the single Array1-01 distant channel. All 16 real recordings and shared references/index were prepared and verified; see SystemCode/data/README.md. ASR reproduction/baselines are in SystemCode/models/asr/README.md; standalone fine-tuning is complete with dev results recorded, while the full real pipeline remains unimplemented.

## Environment and verification

- CI baseline: Python 3.11, Node 22, npm and Ubuntu runners. The frontend maintains only `package-lock.json`, without multiple lockfile systems.
- Text uses UTF-8 and LF, following `.editorconfig` and `.gitattributes`. Paths are repository-relative or configuration-derived; do not hard-code members' absolute machine paths.
- The first Python implementation also adds `SystemCode/backend/requirements-ci.txt` and real tests in `SystemCode/tests/`; CI treats collecting no tests as failure.
- The first frontend implementation also adds package metadata, a lockfile and real tests, providing `lint`, `test:ci` and `build`. Do not fabricate passing checks with empty scripts, ignored exit codes or zero-test allowances.
- PR CI checks small examples, interfaces and logic. Full training, complete AMI downloads and paid API calls run locally after explicit authorization.
- Test new behavior appropriately. Documentation-only or low-impact changes receive necessary checks without meaningless tests.

## Data, models and credentials

- `Dataset/` is the ignored local data root for raw audio, labels, checkpoints, caches and runtime evidence; create it after cloning according to the [data guide](SystemCode/data/README.md).
- Do not commit real `.env` files, secrets, databases, uploaded audio, virtual environments, node_modules or large weights. Provide sanitized examples and model acquisition/version/checksum instructions.
- Split train/validation/test by meeting series and check participant overlap; do not use the test set to select models, thresholds or clustering parameters.
- Final end-to-end tests must not provide true speaker counts or manual speech intervals as inference hints. Identify component experiments with reference inputs separately.
- Standalone model-accuracy experiment code, dedicated experiment tests, per-run reports, result summaries and raw evidence remain local and are not committed or pushed to GitHub. Local research belongs in `SystemCode/experiments/` and `Dataset/local-research/`.
- GitHub retains application/integration code, necessary regression tests, configuration, CI, installation and interface handover instructions. Actual project code changes still follow the PR/CI workflow; do not create separate experiment PRs for local research.
- The user authorized report writing from existing integration evidence and complete local records, covering the full model-adjustment process, results and limitations. State unperformed retests and outstanding quality acceptance honestly; do not invent improvements or completion.

## GitHub collaboration and CI

1. Create short-lived branches from synchronized `main`, for example `feature/a-asr`, `feature/b-diarization`, `feature/c-vad` or `docs/report-outline`.
2. Commit only current task changes. Repository content and PR titles, bodies, summaries, comments and merge notes use English. Conversations with the user may use their preferred language.
3. After self-review and actual verification, create a PR targeting `main`; keep unfinished work Draft.
4. On 2026-10-14, the user confirmed continued MRP automatic merging: ordinary ready PRs automatically squash merge when CI passes for the current commit, the branch contains current main, there are no conflicts and no unresolved changes requested; no human approval is required.
5. PRs modifying `.github/` are not merged by the bot. The agent merges after self-review and CI verification under the user's existing authorization; do not add a human confirmation step.
6. Do not push routine changes directly to main or use force push to resolve synchronization. The owner fixes failures and reruns checks. Initializing main is part of the repository creation task.
7. Automatic merge workflows execute only trusted scripts from main and merge the current head SHA; explicitly trigger main CI after merging. Failures do not automatically roll back.
8. If the current GitHub plan does not support private-repository branch protection, keep the repository private and follow this workflow; do not upgrade the plan or make it public independently.

See [GITHUB_WORKFLOW.md](Miscellaneous/GITHUB_WORKFLOW.md) for complete operations and checks. Each delivery states completed work, actual verification, integration tasks and local/committed/pushed/merged status.

## A stage 9 standalone alignment supplement

This task authorized and provided `SystemCode/models/alignment/` with a fixed pretrained Wav2Vec2 CTC alignment service, standalone CLI and development verification. It takes original audio and an existing Recognition, preserving word identity/text/order and ASR version; failure yields two null times without inserting missing words. aligned denotes only candidates passing frozen acoustic thresholds. See the module README for the model, windowed/global CTC, resource budgets, integration and limitations. This alignment step implements no other models or training. B/C standalone services were subsequently delivered, but the complete HTTP lifecycle remains unconnected; public 19 schema/config shapes are unchanged.

## Postman CLI

Postman CLI is installed on this machine and available for API engineering. Once real APIs exist, add collections and environment templates within the authorized task; commit only sanitized values, never actual credentials in collections. Current CI tests real health and basic HTTP behavior without assuming meeting business interfaces already exist.

## Fixed public model acquisition

The current default A bundle is `Dataset/bundles/medium-hf-v1`; old `medium-http-v1` is retained. Sources are pinned in `SystemCode/config/inference-release.json` by public repository, 40-character commit and manifest byte count/SHA. Prefer existing valid bundles offline. Only when the target directory is absent do explicit HTTP model background preparation, Assembly and CLI infer download the full approximately 4.3 GB A bundle, verify every item and publish atomically. Never overwrite invalid bundles. Ordinary startup and health do not download; validate/preflight only check existing bundles. B/C assets remain independently delivered. Restart the backend after code changes; release success requires actual repository/commit and verification evidence, without fabricated upload status.

## Standalone inference handover

See the [inference guide](SystemCode/models/inference/README.md) for selected Whisper and Robust-Libri bundles, CLI, ASR/AlignmentService, resource limits and B/C interfaces. Model weights and runtime outputs stay in local Dataset; ordinary HTTP still remains queued/vad with processing_ready=false.
