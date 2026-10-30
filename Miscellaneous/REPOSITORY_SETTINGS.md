# GitHub repository settings

Target repository: [HUERJI-code/PRS-MeetTrace](https://github.com/HUERJI-code/PRS-MeetTrace), private, default branch main.

Configured through the GitHub API and read back for verification on 2026-10-14:

| Setting | Actual value |
| --- | --- |
| Visibility and default branch | private, main |
| Merge method | Squash only; merge commits and rebase disabled |
| Delete branch after merging | Enabled |
| Actions | Enabled; only the full SHAs of the three listed official Actions are allowed |
| Default GITHUB_TOKEN | read; token approval of PR reviews disabled |
| Automatic merging | Project-maintained MeetTrace Auto Merge workflow |
| Private main branch protection | API returned HTTP 403, requiring GitHub Pro or a public repository; this repository remains private |

The Actions allowlist contains checkout v7.0.1, setup-python v7.0.0 and setup-node v7.1.0, with commit SHAs matching the workflows. When adding an Action or upgrading its SHA, also check the repository allowlist, maintained by A.

[MeetTrace CI](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499886791) passed on the initial main push; the [first automatic merge workflow run](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499914849) passed, with no PR awaiting merge at that time. Check repository PR and Actions records for actual ordinary PR merges and subsequent CI.

The current plan cannot enforce restrictions against members with write access pushing directly to main or manually bypassing checks. Members must follow the feature branch and PR workflow; automatic merging still checks the current head, successful CI, latest main, reviews and conflicts. The plan was not upgraded, the repository was not made public, and no additional PAT was configured.
