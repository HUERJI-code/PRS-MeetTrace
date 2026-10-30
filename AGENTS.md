# MeetTrace collaboration rules

Read this file, the root [README](README.md), [members.txt](members.txt) and the relevant module guide before changes. Inspect the branch and working tree; preserve others' edits and unpublished local research.

## Current system and ownership

The released route is normalized audio → TCN VAD → fine-tuned Whisper medium/v5 → Robust-Libri global CTC → ECAPA/clustering → word/speaker merge → transcript → source-linked summary. Speaker analysis takes audio and VAD, not ASR text. The local A turn/segment candidate is not the default.

- A / Hu Erji: ASR, shared data, alignment, backend, integration and delivery.
- B / Yan GuanTing: speaker model, clustering, transcript merging, frontend, playback, export and user guide.
- C / Wu TaoYi: VAD, summary service and source checks.

Real processing requires `--model-services`; summaries additionally require `--summary-services` and backend-only provider configuration. The selected summary setup is `gpt-6-luna` with reasoning `none`. Ordinary startup only prepares audio. Preserve completed transcripts if a later summary fails; never silently replace a real service with a mock.

## Contracts and source integrity

- One FastAPI backend, React frontend, SQLite/file storage; API prefix `/api/v1`.
- IDs are strings, JSON uses snake_case, times are seconds on the original recording, intervals are half-open. Restore crop offsets.
- Speaker labels are local to each recording; do not infer real names. Summaries reference stable segment IDs in the current transcript version. Unknown owners/deadlines remain null.
- Read the [API contract](Miscellaneous/API_CONTRACT.md) and update contracts, examples, tests and callers together when changing an interface.
- The selected A bundle is `Dataset/bundles/medium-hf-v1`, pinned by `SystemCode/config/inference-release.json`. Acquisition verifies hashes and publishes atomically; valid existing assets work offline. Missing assets download only through explicit model startup/inference. Invalid existing bundles fail instead of being overwritten.
- Inference, ASR, alignment, shared-data and contract source files participate in the published bundle identity. Do not change their code/manifests for a documentation cleanup; check bundle compatibility for runtime edits.

## Data, credentials and local research

- Git permits only the exact Dataset delivery paths in `.github/scripts/check_repository.py`: the guide, central provenance and seven training-data excerpts. Keep audio at or below 1 MiB, each text file at or below 128 KiB and the collection at or below 2 MiB; provenance verifies every artifact. All other Dataset content stays ignored. Do not pre-create partial runtime bundle directories with examples.
- Do not commit credentials, `.env` files, databases, uploaded/private recordings, environments, caches or downloaded weights. Keep the small reviewed VAD release assets already tracked.
- Use the AMI sources and series splits in the [Dataset guide](Dataset/README.md). References are for training/scoring, not inference hints; test data must not select parameters.
- Accuracy experiment code, per-run reports and individual reports remain local; the named single-row training-data excerpts are the explicit submission exception. Preserve evidence needed to substantiate the final report. Cleanup removes reviewed redundant artifacts, not selected models, current application storage or unique records.
- Prefer gpt-6.1-sol for suitable delegated implementation. The primary agent owns review and acceptance. No desktop/browser control unless the user requests it.

## Verification and Git workflow

- Python 3.11 and Node 22/npm are the CI baseline. Follow UTF-8/LF and the committed dependency files. Avoid machine-specific source paths.
- Run checks appropriate to the change. CI runs infrastructure, Python and frontend lint/test/build checks; zero tests are not a pass. Do not download the full corpus, train models or call paid APIs in CI.
- Work on a short-lived branch from synchronized main; stage only task changes. Repository prose, commits and PR text use English.
- Follow [GITHUB_WORKFLOW.md](Miscellaneous/GITHUB_WORKFLOW.md). Ready ordinary PRs squash-merge after current-head CI, up-to-date main and no conflicts or unresolved requested changes. `.github/` edits require agent review and merge after CI under the standing project authorization.
- No routine direct pushes to main or force pushes. Verify main CI after merging. State local/committed/pushed/merged status accurately.
- User task scope and publishing instructions take precedence. Postman CLI is available for API work; do not include secrets in collections.
