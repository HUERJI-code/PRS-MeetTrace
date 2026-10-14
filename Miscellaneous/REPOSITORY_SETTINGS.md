# GitHub 仓库设置

目标仓库：[HUERJI-code/PRS-MeetTrace](https://github.com/HUERJI-code/PRS-MeetTrace)，私有，默认分支 main。

2026-10-14 已通过 GitHub API 设置并读回核对：

| 设置 | 实际值 |
| --- | --- |
| 可见性与默认分支 | private、main |
| 合并方式 | 仅 squash；禁用 merge commit 和 rebase |
| 合并后删除分支 | 启用 |
| Actions | 启用；仅允许所列三个官方 Action 的完整 SHA |
| 默认 GITHUB_TOKEN | read；不允许 token 批准 PR review |
| 自动合并 | 项目维护的 MeetTrace Auto Merge 工作流 |
| 私有 main 分支保护 | API 返回 HTTP 403，要求 GitHub Pro 或公开仓库；本仓库保持私有 |

Action 白名单为 checkout v7.0.1、setup-python v7.0.0 和 setup-node v7.1.0，对应提交 SHA 与工作流一致。引入新 Action 或升级 SHA 时同时核对仓库白名单，由 A 维护。

首次 main push 的 [MeetTrace CI](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499886791)已成功；[自动合并工作流首次运行](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499914849)已成功，首次运行时没有待合并 PR。普通 PR 的实际合并及合并后 CI 从仓库 PR 与 Actions 记录核对。

当前套餐无法强制拦截有写权限成员直接推 main 或手动绕过检查。成员须遵守功能分支和 PR 流程；自动合并仍会核验当前 head、成功 CI、最新 main、review 和冲突。未升级套餐、未改为公开、未设置额外 PAT。
