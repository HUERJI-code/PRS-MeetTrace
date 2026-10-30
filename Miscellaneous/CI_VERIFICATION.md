# CI workflow verification

## Local checks and initial push

On 2026-10-14, all 47 CI infrastructure unittests passed, as did the repository check. Tests cover the three members' model responsibilities, timeline and source configuration, exclusion of local data, Python/frontend test integration, and automatic merge conditions for head, CI, reviews, branches and files.

The [CI run](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499886791) on the initial main push passed. Repository checks and the CI summary ran; Python and frontend jobs were skipped because application implementation did not yet exist. These infrastructure checks do not establish actual model, application or training results.

## PR-to-main verification steps

This documentation PR adds verified repository settings and is also used to verify the following workflow:

1. Push `docs/verify-ci-workflow` and create an English, non-draft PR targeting main.
2. Run MeetTrace CI on the PR; all applicable checks for the current head must succeed.
3. MeetTrace Auto Merge runs trusted scripts from main and rechecks the current PR and CI.
4. Automatically squash merge, delete the merged branch and explicitly trigger main CI.
5. Pull main and check local/remote commits and workspace state.

Final results for the actual PR, merge and corresponding runs can be viewed in [repository PRs](https://github.com/HUERJI-code/PRS-MeetTrace/pulls?q=is%3Apr) and [Actions](https://github.com/HUERJI-code/PRS-MeetTrace/actions). If a check fails, fix the issue and rerun it; do not describe unfinished steps as passed.
