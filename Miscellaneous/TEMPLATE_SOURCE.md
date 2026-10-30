# Repository structure and requirement sources

## MRP structure reference

This repository follows the user's [RoadGuard MRP repository](https://github.com/HUERJI-code/IRS-PM-2026-08-17-AIS08FT-GRP-Group7-RoadGuard) in organizing code, reports, video and collaboration materials. It reuses project-adapted CI, English PR character checks, automatic merging logic and their regression tests.

MRP business code, road labels, routing rules, experimental results and member details are not migrated into MeetTrace. The seven sections of the root README follow MRP's organization; final PRS deliverables follow the original course briefing.

## Original PRS requirements and project materials

- [PRS Practice Module 7.0 FT](requirements/PRS-Practice-Module-7.0-FT.pdf): dates on page 8, three technique categories on page 9, team and individual deliverables on pages 15–16.
- [Chinese proposal](../ProjectReport/Proposal/MeetTrace_ProjectProposal.docx) and [English proposal](../ProjectReport/Proposal/MeetTrace_ProjectProposal_English.docx).
- [Revised initial presentation](../ProjectReport/Presentations/MeetTrace_First_Presentation_15min_v6.pptx): three models, workflow, architecture and evaluation design.
- [Three-member allocation](TEAM_WORK_ALLOCATION.md): each member is responsible for at least one model.

## Official CI references

- [GitHub workflow_run event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run).
- [GITHUB_TOKEN and event triggering](https://docs.github.com/en/actions/concepts/security/github_token).
- [Private repository branch protection support](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches).

Action versions follow MRP and were checked through the official GitHub API on 2026-10-14. Workflows pin full commit SHAs: checkout v7.0.1, setup-python v7.0.0 and setup-node v7.1.0.
