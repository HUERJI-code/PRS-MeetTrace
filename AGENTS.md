# MeetTrace 项目与 Agent 协作规范

更新日期：2026-10-15。适用范围：本仓库及三名成员使用的 coding agent。

## 项目基线与任务范围

- 项目为 MeetTrace，处理上传的英文会议录音；当前阶段为 A 首轮独立Whisper微调试验完成与dev选模：单一FastAPI、SQLite/文件/版本存储、HTTP上传查询及专用音频runner已实现，既有DTO保持v1.0.0，health为v1.1.0；第7步内部契约/编排/checkpoint与模拟CLI、第8步Whisper small离线推理/dev基线及无词时间Recognition、第9步固定预训练CTC对齐服务/独立CLI/dev候选时间已实现。首轮独立Whisper微调已完成3epoch/198updates，完整4dev最优epoch1 WER30.0305%（原native基线38.0598%），test未使用；其它真实模型及HTTP模型生命周期仍未实现。
- 每次开始先读取本文、[项目范围](Miscellaneous/PROJECT_SCOPE.md)、[分工表](Miscellaneous/TEAM_WORK_ALLOCATION.md)和本次模块 README；查看分支及已有修改，保留其他人的工作。
- 只实现当前授权任务。仓库初始化不包含启动训练、下载完整数据集、调用收费摘要服务或部署系统。
- 角色能从任务确定时直接采用。已有授权内的实现、必要验证和修复持续完成，不重复要求确认。
- 根目录的协作、提交和 CI 规则适用于所有模块；用户的新决定优先，并同步受影响的文档和配置。

## 三人模型与目录责任

| 成员 | 模型 | 配套模块 |
| --- | --- | --- |
| A：项目发起人 | `SystemCode/models/asr/`，Whisper small 微调 | 共享数据、音频预处理、对齐、后端公共入口、配置、数据库与流程编排 |
| B | `SystemCode/models/speaker/`，ECAPA-TDNN 微调 | 说话人嵌入、聚类、人数估计、最终转写合并 |
| C | `SystemCode/models/vad/`，轻量 VAD 训练 | VAD 后端服务、前端、摘要、来源检查和导出 |

每人负责自己模型的样本准备、训练/微调、验证、推理、基线对比、测试、实验记录和报告章节。共享划分由 A 维护，B/C 的片段继承会议划分。公共接口变更同时更新契约、样例和调用方说明；公共入口由 A 统筹。

## 架构与数据约定

- 一套 FastAPI 后端、一套 React 前端和共享 SQLite 存储；内部模块通过服务函数调用。API 前缀 `/api/v1`。
- ID 为字符串，JSON 使用 `snake_case`。录音时间使用原始音频开头起算的秒数，区间为 `[start_sec, end_sec)`。裁剪后必须还原偏移。
- Speaker 标签只在当前录音内有效。归属不清时保留未知值和回听提示，不自动识别真实姓名。
- 转写有版本和稳定片段 ID；摘要引用当前版本中的片段。负责人或期限未知时为空；回听时间从转写查询。
- 摘要失败仍保留转写，单独重试摘要。模拟结果明确标为模拟，不静默替代真实结果。
- 对外接口为[首版设计契约](Miscellaneous/API_CONTRACT.md)，公共 DTO/schema/样例已提供；时间/引用/版本使用公共校验。上传202后专用runner真实解码/标准化，成功停在queued/vad，失败保存audio阶段公开错误；第7步内部服务编排与显式模拟CLI/摘要retry已实现；独立Whisper small预训练ASR及dev基线已实现，但未接HTTP生命周期；其它真实模型/LLM及HTTP retry/export仍未实现，health.processing_ready=false。配置冻结内部16kHz mono、上传1–2通道、3600秒和200MiB；AMI已冻结Scenario-only开发子集：train ES2002/ES2005、dev ES2011、test ES2004，各保留a/b/c/d；Array1-01单远场通道。真实16场及共享references/index已准备与核验，见SystemCode/data/README.md；ASR复现/基线见SystemCode/models/asr/README.md，独立微调已完成并记录dev结果，完整真实pipeline尚未实现。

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
- 记录原始实验、配置、设备、代码版本和失败案例，不编造模型提升或完成状态。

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

本次已授权并提供 `SystemCode/models/alignment/` 的固定预训练 Wav2Vec2 CTC 对齐服务、独立 CLI 与开发验证。它接收原音频及既有 Recognition，保持词身份/文本/顺序和 ASR 版本，失败双null，不补漏词；aligned仅为通过冻结声学门槛的候选。模型、分窗/全局CTC、资源预算、对接和局限见模块README。未实现其它真实模型、训练或HTTP完整生命周期，公共19 schema/config形状保持。

## Postman CLI

本机已安装 Postman CLI，可用于 API 工程。实际 API 建立后可按授权任务增加 collection 和环境模板；只提交脱敏值，不将实际凭据放入 collection。当前 CI 测试真实health及基础HTTP行为，不假设会议业务接口已经存在。

## 首轮Whisper微调试验

独立实现位于SystemCode/experiments/meettrace_whisper_finetune及run_whisper_finetune.py，见[运行与边界](SystemCode/experiments/whisper-finetune-v1.md)。仅现有8场train准备监督样本，固定native协议全4dev选checkpoint，test不碰；本次已通过主审clean exact-head freeze、checkpoint0新wrapper parity与前三update独立核验，再同run显式resume完成。已完成3epoch/198updates，4dev最优epoch1 WER30.0305%，epoch2/3为32.3490%/31.7145%；test未使用，替换/插入上升与no-timestamp训练/native时间戳推理错配见报告；原ASR/alignment执行源码、公共19schema/配置和普通HTTP queued/vad、processing_ready=false保持。

## 最佳FT文字与Robust全局对齐

独立`meettrace_ft_alignment`已在clean freeze `1da86ae`完成4dev/212窗ASR真实重跑、fresh Robust全场概率控制与双臂global CTC；全部原native公开词/字符/CTC精确复现，参考仅在完整预测后诊断。WER38.0598%→30.0305%，候选7658/13307（57.5487%）→8195/16135（50.7902%），来源窗异常19→2/max54.8975→10.1025秒；候选比例下降且自动参考仍有长尾，不替换默认模型/门槛/HTTP。见[报告](SystemCode/experiments/ft-native-robust-global-v1.md)。17项新增原创离线测试、690通过/2Windows skip及6份主审独立proof已完成；历史run loader只接受原clean执行HEAD，后续报告HEAD不伪装原freeze。

## A integration前独立推理交接

显式候选v1已完成独立bundle导出、CPU完整tensor预检、通用CLI与AsrService/AlignmentService装配、资源/取消和B/C接口说明。clean freeze3e3bbce完成整场generic输入及无Git/无experiments/旧Dataset隔离便携真实验收，模型与固定CTC结果精确复现，仍保留低候选比例与2来源异常。751本地测试通过/2skip，16份主审验收与失败证据已归档。生产只需相容执行代码+完整包，不依赖旧训练run、dev索引或Git HEAD。见[A交接报告](ProjectReport/A_PREINTEGRATION.md)。B/C真实模型、HTTP生命周期/任务队列、前端/LLM/retry/export及端到端联调仍待integration，普通HTTP/default/公共19资产不改。

## A 固定路径门槛对照

独立CPU门槛实验已在clean freeze f203f11完成9预注册臂/4dev盲mask与后置诊断，文本、CTC路径/raw时间及非score门槛固定。最宽候选8195/16135→9955/16135（61.6982%），新增global配对中点>1/>2秒14/5、终点43/11，unknown351；候选率不是准确率，working单例不构成改默认依据。原passed时间和2来源异常不变，未GPU/训练/碰test；184旧资产不变。792测试通过/2skip与主审路径/mask/全诊断及52PCM独立复验完成，见[报告](SystemCode/experiments/threshold-ablation-v1.md)。下一步人工校准或ASR协议/更强模型/新训练数据对照须另行授权，本轮不切默认或实现HTTP集成。
