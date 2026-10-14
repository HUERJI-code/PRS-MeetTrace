# 仓库结构与要求来源

## MRP 结构参考

本仓库参照用户的 [RoadGuard MRP 仓库](https://github.com/HUERJI-code/IRS-PM-2026-08-17-AIS08FT-GRP-Group7-RoadGuard)组织代码、报告、视频和协作资料，并复用经项目修改的 CI、英文 PR 字符检查、自动合并逻辑及其回归测试。

MRP 的业务代码、道路标签、路线规则、实验结果和组员信息不迁入 MeetTrace。根 README 的七个栏目是参照 MRP 的组织方式；PRS 的最终交付以课程原文为准。

## PRS 原文与项目资料

- [PRS Practice Module 7.0 FT](requirements/PRS-Practice-Module-7.0-FT.pdf)：第 8 页日期，第 9 页三项技术覆盖，第 15–16 页团队及个人交付。
- [中文提案](../ProjectReport/Proposal/MeetTrace_ProjectProposal.docx)与[英文提案](../ProjectReport/Proposal/MeetTrace_ProjectProposal_English.docx)。
- [修订首次展示](../ProjectReport/Presentations/MeetTrace_First_Presentation_15min_v6.pptx)：三项模型、流程、架构和评估设计。
- [三人分工](TEAM_WORK_ALLOCATION.md)：每人至少负责一个模型。

## CI 官方依据

- [GitHub workflow_run 事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)。
- [GITHUB_TOKEN 与事件触发](https://docs.github.com/en/actions/concepts/security/github_token)。
- [私有仓库分支保护支持](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches)。

Actions 版本参照 MRP 并在 2026-10-14 通过官方 GitHub API 核对，工作流固定完整提交 SHA：checkout v7.0.1、setup-python v7.0.0、setup-node v7.1.0。
