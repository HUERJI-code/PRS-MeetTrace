# MeetTrace 实施计划

## 当前发布与剩余验收（2026-10-28）

A 已发布[固定公开 Hugging Face 推理包](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium)，默认路径为 `Dataset/bundles/medium-hf-v1`，由 `SystemCode/config/inference-release.json` 固定 commit、manifest 字节数与 SHA。匿名完整冷下载、资产校验、有效缓存离线复用和短音频 GPU ASR/CTC 已通过；获取规则见[推理说明](../SystemCode/models/inference/README.md)。模型大文件、实验代码和凭据不进入 GitHub。

2026-10-28 当前交付状态：显式 `--model-services` 已接入真实 TCN VAD、冻结 medium/v5 整段 ASR/全局 CTC 与 B speaker/词级合并；独立 `--summary-services` 已接入真实摘要和重试。OpenAI `gpt-6-luna` / reasoning `none` 已通过多个短样本功能验证。普通启动仍仅准备音频并停 queued/vad。完整会议摘要语义、广泛定量质量评价和跨环境交接仍待验收；本地 turn/segment 候选不在本次发布范围。

A 统筹干净克隆和目标设备完整流程验收；B 负责说话人/界面/用户指南，C 负责 VAD/摘要。B/C 资产交接和三人的冻结系统最终评价仍须完成。当前不写最终报告。以下旧日期记录只说明历史边界。

以下分步验收保留当时边界；B/C 独立模块现已交付。A 未发布的本地 turn/segment 候选只有有限组件验证，真实链与 HTTP 集成仍待验收。 参见[处理路线、调用前提与验证边界](A_PROCESSING_ROUTES.md)。

当前起点为 2026-10-14 的仓库与 CI 基础。分工保持 A Whisper、B ECAPA-TDNN、C VAD。各阶段完成标准比日期更重要，尚未冻结的数据与接口先补齐。

| 阶段 | 目标 | A | B | C | 完成标准 |
| --- | --- | --- | --- | --- | --- |
| 基础建设 | 目录、资料、GitHub 和 CI | 统筹公共配置 | 核查说话人目录 | 核查 VAD 与前端目录 | 本地检查与远程 CI，PR 自动合并及 main 检查可运行 |
| M0 | 数据、接口与样例 | 冻结划分、通道、标注读取和公共对象 | 说话人样本与结果约定 | VAD 标签、语音区间和页面样例 | 三人可用相同样例独立开发 |
| M1 | 基线与模型开发 | 预训练 ASR、对齐、后端；开始微调 | 预训练编码器、聚类；开始微调 | 能量 VAD 基线、神经网络训练；模拟界面 | 每人有模型训练/推理入口和实际测试 |
| M2 | 完整流程 | 编排、存储和 ASR | 说话人分析与转写合并 | VAD、摘要、回听与导出 | 上传到摘要来源回听可完整演示 |
| M3 | 固定系统与实验 | WER、对齐和耗时 | DER、人数和归属 | VAD F1、摘要与界面 | 模型配置冻结，公平对比与失败案例齐全 |
| M4 | 最终交付 | 总稿、启动说明和团队包 | 技术与实验章节、用户指南 | VAD 章节和录屏整理 | 干净环境可复现，报告与演示一致 |

目标在 10 月 30 日前完成交付核对，10 月 31 日按课程要求提交。训练、数据下载和收费 API 在对应任务明确授权后运行；普通 PR CI 用小样例验证。

## A 第1步验收记录（2026-10-14）

公共配置与接口首版完成：输入边界、原录音时间轴、结果/契约版本、严格公共 DTO、HTTP 请求/响应及错误语义、模拟样例与离线测试。见[公共契约](API_CONTRACT.md)。这是 M0 的接口部分，AMI 划分/通道仍未冻结；M0 整体、后端入口和模型功能不据此宣称完成。

本地验收执行公共 pytest、47项 CI 基础测试和仓库检查；远程 CI 与合并结果以当前 PR 记录为准。未执行模型/音频下载、训练或收费摘要调用。下一步只按明确任务实现后端入口，不把契约当作运行中的 API。

## 公共优先步骤与第2步验收（2026-10-14）

此处的“第2步”是公共优先实施顺序中的后端基础，不是分工表的A2数据划分。已明确的前五步为：1公共配置/接口；2后端基础；3SQLite/文件存储；4上传/业务查询；5音频解码/标准化。其余模型、对齐、VAD、合并、摘要、前端和联调按后续明确任务推进，不以阶段编号授权额外实现。

第2步完成单一FastAPI工厂和本地启动入口，公共配置启动校验，真实health/docs/OpenAPI，统一安全错误、请求ID与基础日志。health独立1.1.0，既有配置/结果DTO1.0.0保持兼容。已有83项公共契约测试保留，新测试包括真实uvicorn跨cwd启动→health→停止与错误/日志/配置边界；远程CI和合并证据以当前PR记录为准。

本步没有创建SQLite/上传目录、会议业务路由或mock推理流程；未下载AMI/权重、训练或调用收费API。第3/4步、完整M0/M1仍未完成。[启动与验证说明](../SystemCode/backend/README.md)。

## 第3步验收（2026-10-14）

SQLite有序事务迁移/生命周期、会议内部Repository、服务器命名的有界不可变FileStore、结果历史/current pointer/状态CAS事务已实现。数据库health真实检查schema与FK；1.0.0公共DTO/config和1.1.0 health结构保持。文件/DB不宣称全原子，恢复与局限见后端README。

本地验证包括既有契约、后端/存储/并发测试、真实跨cwd uvicorn启动/健康检查/停止、坏schema实际启动失败脱敏、47项CI基础、仓库/依赖/diff。远程CI与合并证据以本次PR为准。第4步HTTP上传/查询、第5步解码仍未开始，未下载数据/音频/权重、训练或调用摘要API。

## 第4步验收（2026-10-14）

上传/列表/详情/status/transcript/summary及有条件original audio HTTP已接SQLite/FileStore；有界multipart接收、原子SQL登记、snapshot查询、公开domain errors与单Range实现。19个既有schema/config/样例不变。真实本地服务上传→status/list→停止→同DB重启查询烟测通过，边界/失败/日志/FD关闭与基础CI检查按本次PR验收。

上传202保持queued，没有解码worker；第5步解码、模型/pipeline/LLM、summary retry/export仍未实现。普通测试只用tmp合成bytes，不下载音频/数据/模型。远程CI/合并证据以当前PR为准。

## 第5步验收（2026-10-14）

真实容器/帧验证、16k mono PCM16标准化与原时间轴/裁剪offset已实现；固定PyAV18.1.0和NumPy2.3.4 wheel，不依赖系统FFmpeg CLI。专用audio runner接入202后准备、并发token fencing、停止与旧queued恢复；成功停queued/vad，失败保存audio error，无模型pipeline。health.audio如实ready/not_ready，processing_ready=false。内部schema v2迁移，19公共schema/config/样例不变。

本地验收包含4格式现场编码/解码、mono/stereo/静音/脉冲、AAC尾padding及编辑拒绝、采样量化映射、截断/边界/子进程cleanup、两套DB连接互斥、v1历史迁移与rollback、默认CLI真实上传→准备→重启不重复产物，以及既有HTTP/存储/契约与47项infra。兼容范围与失败/恢复边界见后端README；远程CI和合并结果以本次PR为准。不下载AMI/媒体/权重，不训练，不调用LLM，不实现VAD/ASR/speaker/完整编排。

## A 第6步验收（2026-10-14）

AMI Scenario-only开发子集及Array1-01单远场通道已冻结：train ES2002/ES2005、dev ES2011、test ES2004，完整16场。真实官方源已下载、hash冻结、完整解码和共享标注读取/核验；949237016bytes原音频、29663.4749375秒（约8.24h）、81233lexical words/7564segments，跨split物理参与者重合0。实际时长按PCM帧，不使用metadata名义duration。共享reference与audio-only推理索引明确分开，B/Creader和crop split继承可用，19公共schema形状不变。

有界HTTPS下载/不可变缓存、selected-only安全ZIP读取、NXT namespace/href/ID/逐meeting physicalID、原秒时间轴与source provenance均可复查。13个上游nonlexical坏事件与1个nonlexical-only坏segment保留raw值并明确排除，不修造时间。VAD/speaker参考采用含lexical的transcriber segment；词时为上游forced alignment，非手工精确语音边界。口径、运行命令、真实统计和异常见[数据说明](../SystemCode/data/README.md)。

离线测试现场创建原创小XML/PCM，不在CI联网或下载AMI/模型；本地验收包含真实16场prepare→复用→validate，以及公共契约/HTTP/存储/audio/共享数据和47infra回归。远程CI和合并以本次PR为准。本步没有模型专用crop、训练、forced alignment、推理、摘要API或完整pipeline；开发子集不代表完整AMI benchmark或模型效果。

## A 第7步验收范围（2026-10-15）

新增A/B/C六服务严格内部契约、显式同步编排、阶段状态/安全结构化事件、全套模型版本与checkpoint、token/PID创建身份及双revision CAS。VAD→ASR→alignment→speaker→transcript→summary按预测输入执行，不读取AMI reference/真实人数；WordTimeline/转写bundle同事务发布，摘要失败保留转写，单独retry不重跑前阶段。schema3有序迁移保留v1/v2数据与历史；失败rollback、旧owner/旧摘要fencing及版本更新均有行为回归。

显式CLI创建新的原创合成WAV并真实解码后运行mock-*服务，独立默认Dataset/demo DB/storage，demo provenance与meeting/original同事务登记，AudioRecord.is_demo首次保存后不改写。success/silence/processing-failure/summary-failure均可由同一现有后端查询；静音不调用下游模型或摘要。正常HTTP上传仍is_demo=false并停queued/vad，health.processing_ready=false、真实模型not_implemented。内部与CLI摘要retry已实现；HTTP摘要retry已注册（无摘要服务时409，`--demo-services`显式接模拟），HTTP JSON/TXT导出已实现（按版本从不可变历史渲染）。

真实跨cwd CLI→已有run.py→HTTP/Range→停服→retry→重启查询纳入测试，模型/权重/Whisper baseline/WER/真实对齐或合并算法/LLM/前端/导出/数据下载与训练均未执行。同步适配器采用协作式120秒deadline，不能硬终止任意Python callback；详细恢复/集成限制见[编排说明](../SystemCode/backend/meettrace_backend/pipeline/README.md)。本地与远程CI/合并证据以本次PR及交付记录为准。

## A 第8步范围（2026-10-15）

独立预训练Whisper small获取/校验、audio-only长录音推理、四场完整dev corpus WER及Recognition adapter。配置/模型revision/hash冻结、原始预测和reference仅存ignored Dataset；test留最终比较。未微调、forced alignment、真实VAD/speaker/合并/LLM/前端/导出或HTTP模型生命周期集成。复现和测量见SystemCode/models/asr/README.md及实验记录。


## 本地研究与项目集成

准确度改进的调参、模型/对齐对照、专属测试和记录保留本地，不逐轮提交 GitHub。选定方案实际需要的推理/集成代码及回归测试按正常 PR/CI 流程交付；独立模型包与接口见[推理说明](../SystemCode/models/inference/README.md)。当前不写最终报告，integration 后再汇总整个模型调整过程。
