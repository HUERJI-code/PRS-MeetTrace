# MeetTrace 项目与 Agent 协作规范

2026-10-28 当前交付状态：显式 `--model-services` 已接入真实 TCN VAD、冻结 medium/v5 整段 ASR/全局 CTC 与 B speaker/词级合并；独立 `--summary-services` 已接入真实摘要和重试。OpenAI `gpt-6-luna` / reasoning `none` 已通过多个短样本功能验证。普通启动仍仅准备音频并停 queued/vad。完整会议摘要语义、广泛定量质量评价和跨环境交接仍待验收；本地 turn/segment 候选不在本次发布范围。

以下带旧日期或分步编号的未接入/未完成描述记录当时边界；当前行为以本段、[后端说明](SystemCode/backend/README.md)和[推理说明](SystemCode/models/inference/README.md)为准。

当前算法仍为已冻结 medium/v5 整段 ASR + 全局 CTC。显式 HTTP 模型模式装配真实 TCN VAD 与 B speaker/词级合并，使用持久队列和可终止 worker；普通启动保持 queued/vad。摘要未配置时保留转写并如实报告 partial_success，不生成模拟或空摘要。health 1.2.0 的 processing_ready 表示转写处理就绪，summary 单独报告。A turn/segment 候选仍仅在现有本地工作区，未被此集成选用；代码/离线测试不等于完整真实模型验收。参见[后端说明](SystemCode/backend/README.md)和[路线边界](Miscellaneous/A_PROCESSING_ROUTES.md)。

真实摘要已提供独立显式 `--summary-services`、冻结非秘密配置、可终止 worker 和 full/retry 共用调用 gate；可只为已有转写运行 HTTP 摘要重试。默认关闭，启动不请求 provider，key 仅来自服务器环境且不写文件/CLI/数据库/日志。用户选定 OpenAI `gpt-6-luna`、显式 reasoning `none`；本机已通过用户 PyCharm 运行环境中的凭据完成有限真实摘要请求，agent不读取或记录凭据值。105.2秒样本的摘要生成成功且5条要点引用覆盖完整，但仍有2处轻微语义过强，不能宣称语义全面达标或完整会议质量通过；配置 ready 也不能替代质量验收。前述摘要验收时未启动 HF 任务；当前 HF 发布与获取规则见下段。用户已授权基于实际集成证据撰写报告；摘要提示修复已完成完整会议真实复测与逐项来源审查；引用/版本合法且转写保持一致，但少量语气强化和轻微推断仍需人工复核，不据此宣称普遍语义质量通过。


**2026-10-25 当前默认决定：**后续项目 ASR 使用微调后的 Whisper medium full/update 252，采用已冻结 v5 有限解码控制；独立公开入口与默认相对路径见 inference README。旧 small 配置、基线、模型包和历史结果保持冻结，仅用于明确的历史复现。B/C integration、HTTP 模型生命周期和 processing_ready=false 状态不变。

更新日期：2026-10-28。适用范围：本仓库及三名成员使用的 coding agent。下文第3–9步的未接HTTP描述为历史实现边界；当前入口以本文首段和后端说明为准。

## 项目基线与任务范围

- 项目为 MeetTrace，处理上传的英文会议录音。公共契约、FastAPI、SQLite/文件/版本存储、上传查询、音频准备及内部编排已实现；显式模型模式提供真实服务装配与 HTTP worker 生命周期。默认不启用模型；本机真实GPU/HTTP有限功能验收已覆盖一场完整会议、短语音、静音及取消/重启恢复，完整模型与摘要质量评估仍待完成。
- 每次开始先读取本文、[项目范围](Miscellaneous/PROJECT_SCOPE.md)、[分工表](Miscellaneous/TEAM_WORK_ALLOCATION.md)和本次模块 README；查看分支及已有修改，保留其他人的工作。
- 只实现当前授权任务。仓库初始化不包含启动训练、下载完整数据集、调用收费摘要服务或部署系统。
- 角色能从任务确定时直接采用。已有授权内的实现、必要验证和修复持续完成，不重复要求确认。
- 根目录的协作、提交和 CI 规则适用于所有模块；用户的新决定优先，并同步受影响的文档和配置。

## 三人模型与目录责任

| 成员 | 模型 | 配套模块 |
| --- | --- | --- |
| A：项目发起人 | `SystemCode/models/asr/` 历史训练入口；`SystemCode/models/inference/` 当前 Whisper medium 微调默认 | 共享数据、音频预处理、对齐、后端公共入口、配置、数据库与流程编排 |
| B | `SystemCode/models/speaker/`，ECAPA-TDNN 微调 | 说话人嵌入、聚类、人数估计、最终转写合并；前端、导出与摘要重试接口（2026-10-21 起）；用户指南（2026-10-27 起） |
| C | `SystemCode/models/vad/`，轻量 VAD 训练 | VAD 后端服务、摘要服务和来源检查 |

每人负责自己模型的样本准备、训练/微调、验证、推理、基线对比、测试和本地实验记录；integration 后汇总最终报告章节。共享划分由 A 维护，B/C 的片段继承会议划分。公共接口变更同时更新契约、样例和调用方说明；公共入口由 A 统筹。

## 架构与数据约定

- 一套 FastAPI 后端、一套 React 前端和共享 SQLite 存储；内部模块通过服务函数调用。API 前缀 `/api/v1`。
- ID 为字符串，JSON 使用 `snake_case`。录音时间使用原始音频开头起算的秒数，区间为 `[start_sec, end_sec)`。裁剪后必须还原偏移。
- Speaker 标签只在当前录音内有效。归属不清时保留未知值和回听提示，不自动识别真实姓名。
- 转写有版本和稳定片段 ID；摘要引用当前版本中的片段。负责人或期限未知时为空；回听时间从转写查询。
- 摘要失败仍保留转写，单独重试摘要。模拟结果明确标为模拟，不静默替代真实结果。
- 对外接口为[首版设计契约](Miscellaneous/API_CONTRACT.md)，公共 DTO/schema/样例已提供；时间/引用/版本使用公共校验。上传202后专用runner真实解码/标准化，成功停在queued/vad，失败保存audio阶段公开错误；第7步内部服务编排与显式模拟CLI/摘要retry已实现；独立Whisper small预训练ASR及dev基线已实现，但未接HTTP生命周期；HTTP摘要retry已注册（普通服务无摘要服务时409，仅`run.py --demo-services`显式接入模拟摘要）；HTTP JSON/TXT导出已实现；B/C 独立服务已交付，但真实模型/LLM尚未装配到普通 HTTP 生命周期，health.processing_ready=false。配置冻结内部16kHz mono、上传1–2通道、3600秒和200MiB；AMI已冻结Scenario-only开发子集：train ES2002/ES2005、dev ES2011、test ES2004，各保留a/b/c/d；Array1-01单远场通道。真实16场及共享references/index已准备与核验，见SystemCode/data/README.md；ASR复现/基线见SystemCode/models/asr/README.md，独立微调已完成并记录dev结果，完整真实pipeline尚未实现。

## 环境与验证

- CI 基线为 Python 3.11、Node 22、npm、Ubuntu runner。前端只维护 `package-lock.json`，不用多套锁文件。
- 文本为 UTF-8 和 LF，遵循 `.editorconfig` 与 `.gitattributes`。路径相对仓库或从配置读取，不写成员机器的绝对路径。
- 首批 Python 实现同时加入 `SystemCode/backend/requirements-ci.txt` 和 `SystemCode/tests/` 中的实际测试；CI 收集不到测试视为失败。
- 首批前端实现同时加入 package、锁文件和实际测试，提供 `lint`、`test:ci`、`build`。不使用空脚本、忽略退出码或允许零测试的选项伪造通过。
- PR CI 验证小样例、接口和逻辑；全量训练、完整 AMI 下载和收费 API 调用在明确授权后本地执行。
- 新行为完成相应测试；仅文档或低影响修改完成必要检查，不添加无意义测试。

## 数据模型与凭据

- `Dataset/` 为本地数据根目录，存放原始音频、标签、检查点、缓存和运行证据，整体忽略；克隆后按[数据说明](SystemCode/data/README.md)创建。
- 不提交真实 `.env`、密钥、数据库、上传音频、虚拟环境、node_modules 或大型权重。提供脱敏示例与模型获取、版本和校验说明。
- 训练、验证、测试按会议系列划分并检查参与者重合；测试集不用于选模型、阈值或聚类参数。
- 最终端到端测试不提供真实说话人数或人工语音区间作为推理提示。组件参考输入实验单独标明。
- 为提高模型准确度而写的独立实验代码、实验专属测试、逐轮报告、结果摘要和原始证据仅保留本地，不提交或推送到 GitHub。`SystemCode/experiments/` 与 `Dataset/local-research/` 为本地研究位置。
- GitHub 保留项目运行/集成代码、必要回归测试、配置、CI、安装和接口交接说明。项目代码的实际修改仍按 PR/CI 流程提交；本地研究不单独创建实验 PR。
- 用户已授权基于现有集成证据和完整本地记录撰写报告，汇总模型调整全过程、结果和局限；未执行的重测与尚未通过的质量验收须如实标注，不编造提升或完成状态。

## GitHub 协作与 CI

1. 从同步后的 `main` 创建短期分支，例如 `feature/a-asr`、`feature/b-diarization`、`feature/c-vad`、`docs/report-outline`。
2. 只提交当前任务的修改。PR 标题、正文、摘要、评论和合并说明使用英文；业务文档与沟通可中文。
3. 完成自检和实际验证后建立面向 `main` 的 PR，未完成工作保持 Draft。
4. 用户在 2026-10-14 确认沿用 MRP 自动合并：普通就绪 PR 在当前提交 CI 通过、分支包含当前 main、无冲突且无未解决 changes requested 时自动 squash merge，无需人工批准。
5. 修改 `.github/` 的 PR 不由机器人合并；agent 自检并核对 CI 后合并，用户已授权该流程，不增加人类确认步骤。
6. 不直接将日常改动推到 main，不用 force push 解决同步问题；失败后由负责人修改并重跑。初始化 main 是本次建仓任务的一部分。
7. 自动合并工作流仅执行 main 上受信脚本，用当前 head SHA 合并；合并后显式触发 main CI。失败不自动回滚。
8. 若当前 GitHub 套餐不支持私有仓库分支保护，仍保持私有并遵守上述流程；不自行升级套餐或改为公开。

完整操作和检查说明见 [GITHUB_WORKFLOW.md](Miscellaneous/GITHUB_WORKFLOW.md)。每次交付说明完成内容、实际验证、对接事项及本地/提交/推送/合并状态。

## A 第9步独立对齐补充

本次已授权并提供 `SystemCode/models/alignment/` 的固定预训练 Wav2Vec2 CTC 对齐服务、独立 CLI 与开发验证。它接收原音频及既有 Recognition，保持词身份/文本/顺序和 ASR 版本，失败双null，不补漏词；aligned仅为通过冻结声学门槛的候选。模型、分窗/全局CTC、资源预算、对接和局限见模块README。此对齐步骤未实现其它模型或训练；B/C 后续独立服务已交付，但 HTTP 完整生命周期仍未接入，公共19 schema/config形状保持。

## Postman CLI

本机已安装 Postman CLI，可用于 API 工程。实际 API 建立后可按授权任务增加 collection 和环境模板；只提交脱敏值，不将实际凭据放入 collection。当前 CI 测试真实health及基础HTTP行为，不假设会议业务接口已经存在。


## 固定公开模型获取

当前默认 A 包为 `Dataset/bundles/medium-hf-v1`；旧 `medium-http-v1` 保留。来源固定在 `SystemCode/config/inference-release.json` 的公开 repo/40位commit与manifest字节数/SHA。已有有效包优先离线；仅目标目录不存在时，显式HTTP模型后台准备、Assembly及CLI infer下载约4.3GB完整A包并逐项验证、原子发布。坏包不覆盖；普通启动与health不下载，validate/preflight只校验已有包。B/C资产仍独立交付。更改代码后须重启后端；发布成功以真实repo/commit与验证证据为准，不伪造上传状态。

## 独立推理交接

已选 Whisper 与 Robust-Libri 的模型包、CLI、ASR/AlignmentService、资源限制及 B/C 接口见[推理说明](SystemCode/models/inference/README.md)。模型权重与运行产物留在本地 Dataset；普通 HTTP 仍保持 queued/vad 与 processing_ready=false。
