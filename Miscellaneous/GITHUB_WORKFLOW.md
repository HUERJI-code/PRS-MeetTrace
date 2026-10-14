# MeetTrace GitHub 协作与 CI

更新：2026-10-14。用户已确认沿用 MRP 的自动合并流程。

## 日常开发流程

1. 克隆私有仓库并读取 [AGENTS.md](../AGENTS.md)。保持本地已有修改不被覆盖。
2. 从最新 main 创建短期功能分支，完成实现、相关测试和说明。
3. 推送分支并建立目标为 main 的英文 PR。未完成时保持 Draft。
4. 最新 PR 提交触发 MeetTrace CI；修复失败后推送新提交重跑。
5. 普通就绪 PR 满足全部条件后自动 squash merge，无需人工批准。
6. 自动合并后显式触发 main CI；成员或 agent 合并时由 main 的 push 触发。

```bash
git clone https://github.com/HUERJI-code/PRS-MeetTrace.git
cd PRS-MeetTrace
git switch main
git pull --ff-only origin main
git switch -c feature/c-vad
# 完成本次任务及验证后，按具体文件提交
git add <本次修改的文件>
git commit -m "feat(vad): add neural VAD training"
git push -u origin feature/c-vad
```

提交未建立 PR 的功能分支不触发 CI；建立 PR 后的更新、重新打开、编辑描述和转为 Ready 会触发检查。支持 Actions 页面手动运行。不要用 force push 解决同步失败，不直接推送日常修改到 main。

## 检查流水线

工作流见 [ci.yml](../.github/workflows/ci.yml)，使用 Python 3.11、Node 22、npm 和 Ubuntu runner。

| Job | 检查内容 | 何时执行 |
| --- | --- | --- |
| Repository checks | CI 脚本回归、英文 PR 标题/正文、必要目录资料、JSON、Python 语法、本地 Markdown 文件链接、合并冲突标记、禁止提交的本地产物、三个模型分工和原录音时间配置 | 每次执行 |
| Python tests | 安装明确的 CI 依赖，运行 `python -m pytest SystemCode/tests -q` | 后端、数据准备、三个模型、实验或应用测试目录出现 Python 实现时 |
| Frontend checks | `npm ci`、`npm run lint`、`npm run test:ci`、`npm run build` | 前端出现代码或 package.json 时 |
| CI | 汇总实际必需的检查；失败、取消或意外跳过不能通过 | 每次执行 |

初始化时 Python 和前端业务目录只有 README，对应 job 为 skipped。CI 脚本测试仍执行；业务 job 跳过不代表模型或应用通过测试。首次实现必须一并接入实际测试。

Python 实现要求 `SystemCode/backend/requirements-ci.txt` 和 `SystemCode/tests/` 的测试；pytest 收集到零测试失败。前端要求 package 与 npm 锁文件、有效 lint/test:ci/build 和测试文件；不使用 echo、忽略退出码或允许零测试的选项伪造通过。普通 CI 不下载 AMI、训练大模型、调用真实收费 API 或部署。

## 自动合并条件

[auto-merge.yml](../.github/workflows/auto-merge.yml)在 MeetTrace CI 完成后串行核查开放 PR。其脚本只从 main 检出并执行，不执行 PR 脚本或下载 PR 产物。

- PR 非草稿，来源是本仓库，目标为 main，作者有 write、maintain 或 admin 权限。
- 标题和正文非空，符合英文字符规则；没有尚未解决的 changes requested。
- 当前 head 对应的最新受信 CI 运行成功，仓库、工作流、PR、SHA、attempt 和所有 job 均匹配。
- 分支包含当前 main，GitHub 报告可合并且无冲突；合并前重新核对 head、main、review 和 CI，以 head SHA 为条件 squash merge。
- 修改 `.github/`，包括重命名移入/移出的 PR 不自动合并；由 agent 自检并核对 CI 后合并，用户已授权此流程。

Draft 或落后分支不会合并；同步 main、修复冲突、修改描述或解除 changes requested 后重新检查。机器人使用 GitHub 自带短期 `GITHUB_TOKEN`，不要求成员提供 PAT。

机器人合并会显式 dispatch main CI，按 [GitHub token 触发规则](https://docs.github.com/en/actions/concepts/security/github_token)避免缺少合并后验证。dispatch 失败会明确报错并显示合并 SHA；已合并改动不自动回滚，需重跑 main CI 或发修复 PR。

## 本地验证

在仓库根目录执行：

```bash
python -m unittest discover -s .github/scripts -p "test_*.py" -v
python .github/scripts/check_repository.py
```

前者覆盖旧 CI/旧 head、失败重跑、review、分支过期、控制文件修改、合并与 main dispatch 等条件；后者使用 Git 文件清单检查项目资料和实现接入。

## 权限与运行限制

CI 工作流只有 `contents: read`。自动合并 job 具有 `contents: write`、`pull-requests: read` 和 `actions: write`；写权限用于核对后合并及触发 main 检查。仓库只允许 checkout、setup-python、setup-node 三个官方 Action 的已固定 SHA；升级工作流时同步维护白名单。

仓库保持私有。[GitHub 私有仓库分支保护](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches)取决于账号套餐，远程配置实测状态见[仓库设置记录](REPOSITORY_SETTINGS.md)。支持时设置必须 PR、要求 `CI` 成功且分支最新、处理讨论，人工批准数量为零；不支持时流程约定无法强制拦截成员直接推 main。

使用标准 Linux runner、2–10 分钟任务超时、同 PR 旧运行取消，不保存大型构建产物或启用收费 runner。账号 Actions 用量由成员项目共享，当前任务不修改账单或预算。
