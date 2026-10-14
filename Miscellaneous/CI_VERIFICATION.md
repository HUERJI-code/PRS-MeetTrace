# CI 流程验证

## 本地与首次推送

2026-10-14 运行 CI 基础设施的 47 项 unittest，全部通过；仓库检查通过。测试覆盖三人模型责任、时间轴与来源配置、本地数据禁止提交、Python/前端测试接入，以及自动合并的 head、CI、review、分支和文件条件。

首次 main push 的 [CI 运行](https://github.com/HUERJI-code/PRS-MeetTrace/actions/runs/38499886791)成功；仓库检查与 CI 汇总执行，Python 和前端 job 因尚无业务实现跳过。实际模型、应用和训练结果不由这次基础检查证明。

## PR 到 main 的验证步骤

本次文档 PR 补充已核对的仓库设置，同时用于验证以下流程：

1. 推送 `docs/verify-ci-workflow` 并建立英文、非草稿、面向 main 的 PR。
2. PR 运行 MeetTrace CI，当前 head 的全部适用检查成功。
3. MeetTrace Auto Merge 从 main 执行受信脚本，重新核对当前 PR 和 CI。
4. 自动 squash merge，删除已合并分支，并显式触发 main CI。
5. 拉取 main，核对本地与远程提交以及工作区状态。

实际 PR、合并记录和对应 run 的最终结论可在[仓库 PR](https://github.com/HUERJI-code/PRS-MeetTrace/pulls?q=is%3Apr)与[Actions](https://github.com/HUERJI-code/PRS-MeetTrace/actions)查看。若检查失败，修复本次问题并重跑，不能把未完成步骤写成通过。
