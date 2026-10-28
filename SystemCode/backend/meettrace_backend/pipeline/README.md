# 第7步：内部编排与显式模拟对接

## 2026-10-28 当前生命周期补充

显式 HTTP 模型模式已将此编排接入持久模型队列和可终止子进程。装配使用真实 TCN VAD、冻结 medium/v5 整段 ASR、Robust 全局 CTC 与 B speaker/词级合并；默认普通启动仍只完成音频准备。服务配置和启动见[后端说明](../../README.md)，不采用 A 本地 turn/segment 候选。

原同步调用默认仍为120秒协作 deadline；HTTP worker 使用显式受限 deadline，并由父进程执行硬超时、关停与取消。队列 owner 与子进程 pipeline owner 分开记录，子进程结束后才释放领取权。使用稳定 request key 恢复同输入/版本的 checkpoint；已原子发布的转写不重复执行前阶段或增加 revision。结果继续通过短事务、owner 与 current revision CAS 防止旧进程覆盖新结果。

`Services.summary=None` 是明确的禁用状态。完整转写发布后进入 `partial_success/summary`，没有 current summary，也不为静音生成空摘要；摘要 retry 在无服务时返回409。health 1.2.0 的 processing_ready 仅表示转写处理可用，summary 能力独立报告。GPU lease 只协调使用同一部署目录的调用；worker 硬杀后的清理必须核对确切 owner，不能删除其他活跃调用的锁。本机真实GPU/HTTP有限功能验收已通过，范围见后端说明；模型质量benchmark、LLM与跨平台验收仍单独进行。

以下第7步说明保留历史边界；其中“无后台模型队列”和“普通 HTTP 不运行模型”仅适用于当时实现及当前默认无模型启动。

本页保留原 WordTimeline 编排顺序与契约。A 未发布的本地 turn/segment 候选由 A 直接构建粗时间转写，绕过词时间/B word merge，未接本编排或 HTTP。 参见[处理路线、调用前提与验证边界](../../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

本目录实现可复用服务契约、同步编排、短事务阶段/checkpoint、原录音版本与摘要单独重试。本目录负责编排，不承载模型算法或权重；A/B/C 独立服务与导出已在各模块交付，但未装配进普通 HTTP 模型生命周期。正常 HTTP 上传继续真实音频准备后停在 `queued/vad`、`is_demo=false`；应用 lifespan 不启动模型任务。health 的 `processing_ready=false` 和模型 `not_implemented` 保持真实含义。

## 显式模拟运行

在仓库根运行（脚本也能从任意 cwd 用绝对路径调用；相对 DB/storage 始终以仓库根解析）：

```powershell
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario success
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario silence
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario processing-failure
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py create --scenario summary-failure
```

每次创建新的两秒原创合成 WAV，使用相同真实解码/标准化入口。模拟语音内容并非从波形识别；固定输出 `[MOCK] Synthetic demonstration.`。默认隔离到忽略的 `Dataset/demo/meettrace.sqlite3` 与 `Dataset/demo/meetings`，拒绝生产默认 DB/storage。可以通过 `--database` 和 `--storage` 显式指定另一组隔离目录，两项放在子命令之前。

创建会议、原文件与 `synthetic-pcm-demo-v1` provenance 在同一事务登记，任何 audio runner 领取前已提交；AudioRecord 首次发布时据会议 provenance 写入 `is_demo=true`，随后仍不可变。模拟 services 只接受带此 provenance 且已标记 demo 的会议，版本全部为 `mock-*`。正常 HTTP 上传即使使用这个数据库仍无 demo provenance，准备后 `is_demo=false`，不能交给这些模拟服务。

使用已有唯一后端查询模拟记录，无第二个 app：

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
.venv/Scripts/python.exe SystemCode/backend/run.py --port 8000
```

CLI JSON 给出 meeting_id 和 ProcessingStatus。原有 `/api/v1/meetings`、详情、status、transcript、summary、audio/Range 都可查询。processing-failure 在 ASR 故意失败，公开安全错误，不发布伪转写；summary-failure 保留转写，状态为 `partial_success/summary` 与 `summary_failed`、无 current summary。静音只调用 VAD，生成空 intervals/words/speakers/segments 和空摘要，不调用 ASR/对齐/speaker/合并/摘要服务。

对摘要失败记录单独重试：

```powershell
.venv/Scripts/python.exe SystemCode/backend/run_pipeline_demo.py retry-summary RETURNED_ID --transcript-revision 1 --request-key retry-1
```

只调用 summary；校验确切当前 transcript_revision、历史下一 summary_revision，成功后同 key 重复调用幂等，不重复推理。可在已有后端运行时执行，或停服后执行并重启查询。旧 transcript、变更输入/配置、被其他请求更新的 summary 和已有成功 summary 的新 retry 请求均冲突；失败后可同 key 重试同配置，或用新 key 明确选择新摘要配置。HTTP `/summary/retry` 复用 `claim_summary`（请求内同步）与 `finish_summary`（后台），每次请求使用新 key，见[后端说明](../../README.md)的HTTP摘要重试。

## B/C 适配接口

见 [contracts.py](contracts.py) 的六个 Protocol 和严格 DTO。A 提供 `Pipeline(repository, audio_runner, services)`；B/C 只实现服务函数并构建 `Services`，无需另建 FastAPI 或读 SQLite。

| 阶段 | 输入 | 返回类型 | 所属 |
| --- | --- | --- | --- |
| vad | Recording, Context | SpeechIntervals | C |
| asr | Recording, predicted SpeechIntervals, Context | Recognition（无伪词时间） | A |
| alignment | Recording, predicted SpeechIntervals, Recognition, target transcript_revision, Context | WordTimeline | A |
| speaker | Recording, predicted SpeechIntervals, Context | SpeakerTimeline | B |
| transcript | Recording, WordTimeline, SpeakerTimeline, target transcript_revision, Context | TranscriptResult | B |
| summary | TranscriptResult, target summary_revision, Context | SummaryResult | C |

`Recording` 只含录音身份、经 hash/真实 WAV 头/样本数验证的16k mono PCM16文件路径、时长和原秒时间轴，offset=0。函数参数没有 Repository、AMI references、真实人数或 physical speaker ID。原始录音通道/标题/人工标签也不作为预测提示。裁剪由适配器使用已有 ClipMap 正确加 offset，返回原秒时间；禁止整体缩放。服务不得修改输入文件。进程内对象在调用边界复制，不能通过修改前阶段对象绕过验证。

构建示意（每个 callable 应按上表签名实现，真实实现留后续任务）：

```python
from meettrace_backend.pipeline import Pipeline, Services, Versions

services = Services(
    versions=Versions(vad='vad-config-v1', asr='asr-config-v1',
        alignment='alignment-config-v1', speaker='speaker-config-v1',
        transcript='merge-config-v1', summary='summary-config-v1'),
    vad=vad_service, asr=asr_service, alignment=alignment_service,
    speaker=speaker_service, transcript=transcript_service, summary=summary_service,
)
# Explicit owner code calls this only after actual adapters have been supplied:
status = Pipeline(repository, audio_runner, services).run(meeting_id, request_key='initial')
# New deliberate transcript generation uses a new key, such as 'revision-2'.
```

各服务在开始及长循环内调用 `context.check()`；返回后编排再次检查取消和 deadline。默认/上限120秒为**协作式 deadline**，不能硬中断任意 Python callback，也不宣称限制模型进程内存。未来真实模型若需硬超时/资源限制须另加可终止的 worker adapter；本步无额外依赖/模型 worker。现有音频解码子进程仍使用其独立硬限制。

每个输出重新执行公共模型验证，额外核对确切 meeting/duration/目标 revision 和声明 model_version（WordTimeline 的 model_version=ASR版本、alignment_version=对齐版本）。全套六服务版本保存在内部 job，不扩充19个公共 schema。Recognition word_id 唯一；alignment 不得改词身份、顺序和文本。合并片段必须顺序完整覆盖识别词，不拆分单个识别词；speaker 身份必须来自 SpeakerTimeline。aligned 片段的首尾时间必须来自其覆盖词，含 failed word 的片段必须保留 null 时间及 needs_review；其余片段可保持可靠时间。合并可改变空白，不能改写识别内容。摘要额外验证当前版本、历史序号及来源 segment ID；结构验证不评判 LLM 语义是否获证据支持。

## 事务、恢复与局限

SQLite schema3 有序新增 demo_provenance、pipeline_jobs、pipeline_checkpoints 及唯一活跃会议索引，保留 v1/v2 会议、文件、音频 pointer 和结果历史。迁移失败整次 rollback。短事务领取 token/PID/进程创建 stamp；独立连接同会议不能双处理。服务调用期间不持 DB 写锁，不按 lease 过期抢活进程。恢复核对进程创建身份与同进程活跃 token，死亡/已退出的 owner 可恢复；不提供后台模型队列或自动失败重试。

每阶段开始写 ProcessingStatus，验证完成后保存私有 checkpoint 和 job 配置/input hash；这些是持久化阶段记录。另经传入 AudioRunner 的 logger 发出结构化 `pipeline_stage` 事件，仅含生成的 job_id、固定 stage/outcome，不含转写、版本、原始异常或路径；显式 CLI 默认静默 logger，输出只保留结果 JSON。仅恢复同 request key、同规范化音频/元数据、同服务版本且仍匹配 current revisions 的已验证 checkpoint，不重新执行它们。阶段失败前已获得的预测保留在 checkpoint，但未经完整 bundle 的 words/speaker/transcript 不成为公共 current。配置改变须用新 request key；不会覆盖旧 checkpoint。

完成合并后 VAD/words/speaker/transcript、current pointers、转写状态与 job 的目标 revision 在同一事务发布；WordTimeline 与 transcript 一起推进，避免 alignment 成功但后来失败造成序号漂移。新转写清 current summary、保留旧 summary 历史。摘要事务再次 CAS 两个 current revision 和 owner，旧/inflight 摘要不能覆盖新转写。失去 CAS 的 owner 仅释放自身 job，不改后来会议状态，其他进程可立即领取新请求。

转写一旦发布，full 请求即使重启也不重跑前阶段；摘要失败或该时刻取消后必须显式 retry-summary。成功 full 同 key 幂等返回当前状态；新 full key 才明确创建下一转写版本。若其他内部调用方绕过 bundle 单独写 WordTimeline，造成 words/transcript 历史序号不一致，编排安全冲突，不强制覆盖已有历史。所有应用内模型调用应使用这套编排写入路径。

原始异常内容不写公开状态/CLI；仅保留安全类别及阶段。服务错误不会伪装 completed。文件与 SQLite 仍遵循现有 FileStore 崩溃恢复边界；当前不支持恶意本地程序同时改写管理目录，也不把回调本身当作安全沙箱。

测试覆盖真实合成音频→CLI跨cwd→已有 run.py→HTTP/Range→停止→摘要重试→重启查询、正常上传隔离、阶段顺序/空/失败、部分对齐/坏输出/引用、取消/事务rollback、checkpoint重启、两连接互斥、并发旧摘要、版本历史及 v2→3迁移/失败回滚。

第8步ASR独立基线与Recognition adapter已实现，见SystemCode/models/asr/README.md；此处原有模型未实现描述指完整pipeline/lifecycle，普通HTTP与health readiness保持不变。

第9步提供独立 `meettrace_alignment.runtime.CtcAlignmentService`，实现 `AlignmentService`，见[对齐说明](../../../models/alignment/README.md)。加入 models/alignment、models/asr、backend、data 的 import path，显式构造离线 Runtime、传 expected_asr_version，并注册 service.version 到 Services.versions.alignment。输入只有原音频/Recognition，speech仅核验身份不裁剪；模型版本/目标revision/词ID与原文保持，failed双null。aligned是通过冻结CTC heuristic的候选，不代表人工验证时间；新服务未注册普通HTTP生命周期或替代其它模拟服务。
