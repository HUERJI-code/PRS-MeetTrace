# MeetTrace GitHub collaboration and CI

Updated: 2026-10-14. The user confirmed continued use of the MRP automatic merge workflow.

## Routine development workflow

1. Clone the private repository and read [AGENTS.md](../AGENTS.md). Preserve existing local changes.
2. Create a short-lived feature branch from latest main; implement changes, relevant tests and documentation.
3. Push the branch and create an English PR targeting main. Keep unfinished work Draft.
4. The latest PR commit triggers MeetTrace CI; fix failures and push a new commit to rerun.
5. Ordinary ready PRs automatically squash merge once all conditions hold, without human approval.
6. Automatic merging explicitly triggers main CI; member/agent merges trigger it through the main push.

```bash
git clone https://github.com/HUERJI-code/PRS-MeetTrace.git
cd PRS-MeetTrace
git switch main
git pull --ff-only origin main
git switch -c feature/c-vad
# After completing this task and verification, stage specific files
git add <files-changed-for-this-task>
git commit -m "feat(vad): add neural VAD training"
git push -u origin feature/c-vad
```

Pushing a feature branch without a PR does not trigger CI. Once a PR exists, updates, reopening, description edits and marking Ready trigger checks. Manual runs are available on the Actions page. Do not use force push to resolve synchronization failures or push routine changes directly to main.

## Check pipeline

See [ci.yml](../.github/workflows/ci.yml), using Python 3.11, Node 22, npm and Ubuntu runners.

| Job | Checks | When run |
| --- | --- | --- |
| Repository checks | CI script regressions, English PR title/body, required directories/materials, JSON, Python syntax, local Markdown file links, merge conflict markers, prohibited local artifacts, three model responsibilities and original-recording time configuration | Every run |
| Python tests | Install explicit CI dependencies; run `python -m pytest SystemCode/tests -q` | When Python implementation appears in backend, data preparation, any model, experiments or application test directories |
| Frontend checks | `npm ci`, `npm run lint`, `npm run test:ci`, `npm run build` | When frontend code or package.json appears |
| CI | Aggregate actually required checks; failures, cancellations and unexpected skips cannot pass | Every run |

At initialization, Python/frontend application directories contain only READMEs, so their jobs are skipped. CI script tests still run; skipped application jobs do not mean model/application tests passed. The first implementation must include real tests.

Python implementation requires `SystemCode/backend/requirements-ci.txt` and tests in `SystemCode/tests/`; zero collected pytest tests fail. The frontend requires package metadata, an npm lockfile, working lint/test:ci/build and test files. Do not fabricate passes with echo, ignored exit codes or zero-test allowances. Ordinary CI does not download AMI, train large models, call paid real APIs or deploy.

## Automatic merge conditions

[auto-merge.yml](../.github/workflows/auto-merge.yml) checks open PRs serially after MeetTrace CI completes. It checks out and executes scripts only from main, without running PR scripts or downloading PR artifacts.

- The PR is non-draft, originates in this repository, targets main, and its author has write, maintain or admin permission.
- Title and body are nonempty and meet English character rules; there are no unresolved changes requested.
- The latest trusted CI run for the current head succeeded, with matching repository, workflow, PR, SHA, attempt and all jobs.
- The branch contains current main, and GitHub reports it mergeable without conflicts. Recheck head, main, reviews and CI immediately before a squash merge conditional on head SHA.
- PRs modifying `.github/`, including renames into/out of it, are excluded from automatic merging. The agent merges after self-review and CI verification under the user's existing authorization.

Draft or stale branches are not merged. Recheck after synchronizing main, fixing conflicts, editing descriptions or resolving changes requested. The bot uses GitHub's short-lived built-in `GITHUB_TOKEN`; members need not supply PATs.

Bot merges explicitly dispatch main CI, following [GitHub token triggering rules](https://docs.github.com/en/actions/concepts/security/github_token) to ensure post-merge verification. Dispatch failures report an error and the merge SHA. Merged changes do not automatically roll back; rerun main CI or submit a fix PR.

## Local verification

Run from the repository root:

```bash
python -m unittest discover -s .github/scripts -p "test_*.py" -v
python .github/scripts/check_repository.py
```

The former covers stale CI/head, failed reruns, reviews, stale branches, control-file changes, merging and main dispatch. The latter uses the Git file list to check project materials and implementation integration.

## Permissions and runtime limits

The CI workflow has only `contents: read`. The automatic merge job has `contents: write`, `pull-requests: read` and `actions: write`; write permission supports verified merging and triggering main checks. The repository allows only pinned SHAs for official checkout, setup-python and setup-node Actions; maintain the allowlist when upgrading workflows.

The repository remains private. [GitHub private repository branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches) depends on the account plan; see [repository settings](REPOSITORY_SETTINGS.md) for verified remote status. Where supported, require PRs, successful `CI`, an up-to-date branch and resolved discussions, with zero required human approvals. Without support, workflow agreements cannot enforce restrictions against members pushing directly to main.

Use standard Linux runners, 2–10 minute job timeouts and cancellation of older runs on the same PR; do not store large build artifacts or enable paid runners. Account Actions usage is shared across members' projects; this task does not change billing or budgets.
