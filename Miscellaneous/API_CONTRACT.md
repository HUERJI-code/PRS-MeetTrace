# MeetTrace 公共接口契约：既有结果 v1.0.0 + 独立 health v1.2.0

## 2026-10-28 当前模型模式

显式 HTTP 模型模式将真实 TCN VAD、冻结 medium/v5 整段 ASR + Robust 全局 CTC 和 B speaker/词级合并接入同一后端。默认启动仍只做音频准备，停在 queued/vad。此入口不启用 A 本地 turn/segment 候选，不包含 LLM 接入或完整真实模型质量验收。

HealthResponse 的两个版本字段及 OpenAPI `info.version` 为 **1.2.0**，`processing_ready` 为严格布尔值：数据库、音频准备和转写 worker 都就绪才为 true。`capabilities.summary` 独立报告；转写就绪不代表摘要可用。默认无模型时 processing_ready=false；模型模式未配置摘要服务时 summary=not_ready，默认未启用模型时为not_implemented。既有1.0.0结果/配置及模拟样例结构保持不变。

未配置摘要服务时，真实或静音转写均保存后进入 `partial_success/summary`、`summary_status=failed`、`summary_revision=null`，current summary 为 null；GET transcript、原录音和转写导出可用。GET summary 返回502 summary_failed，POST summary/retry 返回409 result_not_ready。不得用空 SummaryResult 或模拟内容冒充已配置服务。

| 新路由 | 请求与响应 |
| --- | --- |
| POST /api/v1/meetings/{meeting_id}/cancel | 路径 ID，无 query。可取消模型任务返回202 AcceptedResponse，表示取消请求已登记；继续查询 status。会议不存在404 meeting_not_found；终态或无可取消模型任务409 result_not_ready/version_conflict；非法ID/query为422 invalid_request。 |

取消请求不会提前把仍运行的 worker 报为已终止。owner 确认子进程结束后发布终态；无已保存转写时为 failed 与 processing_failed，有转写时为 partial_success/summary 与 summary_failed。既有 error.code 枚举不扩充，具体原因位于 error.details.reason（processing_cancelled、processing_timeout、processing_interrupted 或 summary_not_configured）；摘要禁用使用 summary_not_configured。已发布的转写和历史结果保留。关停前终止 worker、等待资源释放，再关闭数据库；未发布转写的任务可在重启后用相同输入、服务版本和 request key 恢复 checkpoint。取消或硬超时不会自动生成新请求重试，已发布转写不会被 full 重放产生新版本。

下文第2–9步的未接模型/health1.1.0描述保留为历史契约记录；当前行为以本节和[后端说明](../SystemCode/backend/README.md)为准。

2026-10-14：A 第1步冻结。第1步对象/会议接口保持1.0.0设计契约；第2步已实现基础HTTP服务，health/docs/OpenAPI及第4步上传/常用查询实际可用。SQLite/内部文件与版本存储已实现；第4步上传/查询已实现；第5步真实音频解码/标准化runner已实现；第7步内部编排和显式模拟CLI/摘要单独retry已实现，HTTP摘要retry已注册（见文末），HTTP JSON/TXT导出已实现（见文末），真实模型仍未实现。B/C 可直接使用公共 DTO、JSON Schema 和模拟样例进行独立开发。

## 公共配置

[配置](../SystemCode/config/project.example.json)通过 `meettrace_contracts.config.load_config` 严格验证。以下为首版工程默认值，可在新契约版本中调整；不是模型性能结论。

| 项目 | 冻结值 |
| --- | --- |
| API 前缀 | `/api/v1` |
| 上传容器/编码 | WAV（PCM）、FLAC、MP3、M4A（AAC）；只含一条音频流，无视频；扩展名/MIME 不代替解码验证 |
| 上传原始音频 | 1 或 2 通道，8,000–96,000 Hz；正时长，最长 3,600 秒，文件内容最大 209,715,200 字节（200 MiB） |
| 内部标准音频 | 16,000 Hz、单声道、PCM16 WAV；立体声以两通道算术平均降混，再重采样；保留原录音与时间轴 |
| 时间 | 相对原录音开头的有限非负秒数；有效区间 `[start_sec,end_sec)`，`end_sec > start_sec`，不得越过原时长 |
| 契约/结果 schema | `contract_version=1.0.0`、`result_schema_version=1.0.0` |
| 文本/身份 | 英文；JSON snake_case；ID 为长度1–128的字母数字/下划线/连字符，开头字母或数字 |

16kHz mono 与 [Whisper 官方加载源码](https://github.com/openai/whisper/blob/main/whisper/audio.py)及 [SpeechBrain ECAPA 官方模型卡](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb)的输入兼容要求一致（2026-10-14 核验）。上传格式、60分钟和200MiB是项目工程选择；Whisper 的模型窗口不能解释为录音总时长限制。第5步使用固定PyAV18.1.0 wheel所带FFmpeg库真实验证/解码；无需系统FFmpeg CLI。具体容器编辑与编码兼容边界见后端README，不保证任意带这些扩展名的媒体均可处理。

上传通道数不同于 AMI 麦克风选择。第6步已冻结Scenario-only开发子集（train ES2002/ES2005、dev ES2011、test ES2004，各a/b/c/d）；`data.microphone_channel=Array1-01`，`data.partition_manifest=SystemCode/data/ami.selected.json`。仅填入既有配置字段值，19公共schema形状保持不变；真实准备与参考标签口径见[数据说明](../SystemCode/data/README.md)。对齐工具、VAD结构/阈值、聚类阈值、摘要API型号与预算保持后续任务决策。

## 对象与验证入口

权威模型位于 [meettrace_contracts](../SystemCode/backend/meettrace_contracts/__init__.py)，导出的 [JSON Schema](../SystemCode/config/contracts.schema.json)和 [模拟样例](../SystemCode/config/contract.examples.json)由代码生成。模型 `model_validate_json` 校验 JSON，Python 调用使用严格 `model_validate`。未知字段、字符串冒充数字、非有限数值均拒绝。字段默认值是契约的一部分；未定义字段不得默默扩展。

JSON Schema 支持字段类型/枚举/取值范围，**不表达 Python 跨字段和跨对象校验**。接收内部对象必须运行模型验证，摘要/导出必须额外调用 `validate_summary`/`validate_export` 或使用含结果的 `MeetingDetail`；前端只校验 schema 不足以验证引用有效。校验不实现模型推理、处理状态转换或证据语义判断。

| 对象 | 必需信息与约束 |
| --- | --- |
| AudioRecord | meeting_id、title、original_filename、format、upload_bytes、duration_sec、原采样率/通道、内部采样率/通道、audio_url、is_demo；本记录为解码后元数据，不作为上传202回复 |
| SpeechIntervals | meeting_id、duration_sec、model_version、intervals；原录音时间、有序、不重叠；无语音返回空列表 |
| WordTimeline | meeting_id、duration_sec、model_version、alignment_version、transcript_revision、words；word_id 唯一，已知时间按起点排序 |
| SpeakerTimeline | meeting_id、duration_sec、model_version、speakers、intervals；speaker_id 与 label 唯一；允许重叠区间和未知归属 |
| TranscriptResult | meeting_id、duration_sec、model_version、transcript_revision、language、speakers、segments；segment_id 唯一，片段可为多词话轮，不要求单一 word_id |
| SummaryResult | meeting_id、transcript_revision、summary_revision、model_version、status=completed、key_points、decisions、action_items；所有条目 item_id 唯一，引用列表非空且不重复 |
| ProcessingStatus | meeting_id、stage、status、summary_status、transcript_revision、summary_revision、可空 progress_percent/error；未知进度为 null，不编造百分比 |
| ExportResult | meeting_id、transcript_revision、可空 summary_revision、format=json/txt、download_url；导出版本与已选择结果一致 |
| ErrorResponse | code、message、可空 details（字符串键值）、request_id；不返回密钥、内部路径或堆栈 |

所有对外对象和内部结果包含两个版本字段（既有对象1.0.0，新增health1.1.0）。请求 DTO（UploadMetadata、ListRequest、SummaryRetryRequest、ExportRequest）无需结果版本字段。AcceptedResponse、MeetingDetail、MeetingListResponse 是首批响应模型。

Word/Segment 包含 text、alignment_status、start_sec/end_sec。`aligned` 要求成对有效时间；`failed` 要求两个时间都为 JSON `null`。失败词保留文字和位置顺序，不伪造零秒。已知区间不能越过 duration_sec；转写允许语音重叠，按已知起点排序。片段没有有效时间时界面不给回听跳转。

Speaker 标签为 `Speaker 1` 等，只在 meeting_id 内有效；不得用于跨会议认人或自动生成真实姓名。speaker_id 未知使用 null；未知、uncertain、overlap 或片段对齐失败必须 `needs_review=true`。摘要行动项 owner/due_date 未知使用 null，不填空字符串或猜测；期限为带证据的原文描述，不强行解析成日期。

每次重生成转写递增 transcript_revision；同一版本内 segment_id 不变，新版本不保证 ID 延续。摘要生成/重试递增 summary_revision，绑定明确 transcript_revision。引用必须存在于该版本片段中。回听时间从指定转写查询，摘要没有自己的时间字段。重生成转写后旧摘要是历史记录，当前 summary 为 null、summary_status=stale、summary_revision=null。公共验证拒绝旧摘要混入当前详情/导出；历史保存与状态更新留给后续编排实现。

## 状态与空结果

status：queued、processing、completed、partial_success、failed。stage：upload、audio、vad、asr、alignment、speaker、transcript、summary、done。summary_status：not_started、queued、processing、completed、failed、stale。

- queued/processing 可没有结果，error=null。
- completed 要求 stage=done、当前转写与摘要版本齐全。
- 纯静音成功返回空 intervals/words/speakers/segments 与空摘要数组，仍有版本；不生成虚构要点。
- failed 带 error；当前没有转写时 transcript_revision=null。已保存转写不会因摘要失败而删除。
- 摘要失败返回 partial_success、summary_status=failed、转写版本非空、summary_revision=null、error.code=summary_failed。GET 转写与转写导出仍成功。
- 对齐失败保留空时间与复核提示；是否使整体失败由后续流程策略决定。

模拟夹具标记 `synthetic=true`，每个 AudioRecord 使用 `is_demo=true`，model_version 使用 mock/no-speech 标记。它们不代表任何模型性能或服务验收结果。

## HTTP 设计

所有路径以下表 `/api/v1` 为前缀。JSON 响应 Content-Type 为 application/json、UTF-8，二进制下载除外。所有 JSON 错误使用 ErrorResponse；成功响应不包装为任意 `data`。第4步已实现上传、列表、详情、status、audio、transcript、summary路由（audio需已解码元数据）；表中摘要重试与两类export路由见文末实现说明（早期未注册时为基础路由404 invalid_request。

| 方法与路径 | 请求 | 成功响应 | 主要错误 |
| --- | --- | --- | --- |
| POST /meetings | multipart/form-data：file 必需且唯一；title 可空（缺省用原文件名），language=en；对应 UploadMetadata。大小限制计 file 内容，不计 multipart 开销 | 202 AcceptedResponse：meeting_id、排队 ProcessingStatus、status_url；此时尚无已解码 AudioRecord | 413 upload_too_large；415 unsupported_audio；422 invalid_request |
| GET /meetings | query offset=0、limit=20（1–100）；ListRequest | 200 MeetingListResponse：items 为 meeting_id/title/processing、total/offset/limit；稳定按创建时间降序，同时间 meeting_id 升序 | 422 invalid_request |
| GET /meetings/{meeting_id} | 路径 ID | 200 MeetingDetail：audio、processing、可空 transcript/summary；尚未解码时用状态路由查询，详情返回409 | 404 meeting_not_found；409 result_not_ready |
| GET /meetings/{meeting_id}/status | 路径 ID | 200 ProcessingStatus，失败任务仍是200并在对象内报告失败 | 404 meeting_not_found |
| GET /meetings/{meeting_id}/audio | 原上传录音；可选 Range: bytes=start-end（仅单区间） | 200 原文件或206范围内容；Content-Type 为实际容器 MIME，Accept-Ranges: bytes、Content-Length；206 Content-Range；无需标准化音频 | 404 meeting_not_found；409 result_not_ready；416 range_not_satisfiable，附 Content-Range: bytes */长度 |
| GET /meetings/{meeting_id}/transcript | 当前版本；不支持历史 revision query | 200 TranscriptResult；静音也是200空结果 | 404 meeting_not_found；409 result_not_ready；422 processing_failed（无可读转写） |
| GET /meetings/{meeting_id}/summary | 当前版本；不支持历史 revision query | 200 SummaryResult；静音也是200空数组 | 404 meeting_not_found；409 result_not_ready/version_conflict（旧摘要）；502 summary_failed |
| POST /meetings/{meeting_id}/summary/retry | application/json SummaryRetryRequest，transcript_revision 必需 | 202 AcceptedResponse；仅摘要任务，不运行音频模型；支持失败/过期摘要重试，不重复创建会议 | 404 meeting_not_found；409 result_not_ready/version_conflict（版本变化、任务已运行或摘要已完成）；422 invalid_request |
| GET /meetings/{meeting_id}/export | query ExportRequest：format=json/txt、transcript_revision 必需、summary_revision 可空 | 200 ExportResult，含同源 download_url；summary_revision 缺省只导出转写，不隐式附加摘要 | 404 meeting_not_found；409 result_not_ready/version_conflict；422 invalid_request |
| GET /meetings/{meeting_id}/exports/{export_id} | 上一步返回的不可变导出下载 URL | 200 application/json 或 text/plain; charset=utf-8；Content-Disposition: attachment；readable-v1 链接为精简内容文档/文本；旧链接保持 ExportDocument/原文本 | 404 meeting_not_found（会议或导出不存在） |

摘要重试没有 body 缺省版本，导出请求中的版本也不能缺省；避免用户点击时转写恰好被替换。并发检查与任务锁由后续存储层实现。URL 是同源相对路径，不允许凭空的外部音频或下载地址。原录音 MIME 建议 WAV audio/wav、FLAC audio/flac、MP3 audio/mpeg、M4A audio/mp4；实际媒体元数据权威，播放器 Range 不重置时间轴。

补充错误语义：422 duration_exceeded/audio_decode_failed 在异步解码阶段记录为 failed 状态内的 error，而非回溯修改已返回的202。模型失败为 processing_failed。500 internal_error 为未知服务器异常。HTTP 参数文本需入口显式解析为整数后严格校验，不对公共 DTO 开启宽松转换。

## 版本兼容和验收

/api/v1 表示 HTTP 主版本；两个 1.0.0 字段表示精确结构版本。增添/删除/改变字段、枚举或默认值需更新契约、schema、样例和调用方；新增独立对象可使用新版本并保留已有对象的精确版本和结构；不直接让严格消费者接受未知字段。结果 revision 为每个会议的内容序号，与 schema 版本独立。

本步验收：配置已验证、九类公共对象与首批请求/响应已定义、正常/静音/处理失败/摘要失败样例已验证、离线测试覆盖边界/时间/归属/引用/版本/schema漂移；不下载音频/模型、不调用收费 API。执行命令见[后端说明](../SystemCode/backend/README.md)。远程 CI 和合并状态以本次 PR 为准，不将本地测试说成在线服务验证。

## 第2步已实现的基础HTTP契约

新增HealthResponse（独立contract_version/result_schema_version=1.1.0），不会更改既有Wire、DTO、配置或模拟夹具的1.0.0结构/版本。OpenAPI info.version=1.1.0表示目前应用接口集合版本。schema导出追加HealthResponse；既有类型的结构通过冻结hash回归测试核对，不自动让旧消费者接受新字段。

| 路由 | 实际行为 |
| --- | --- |
| GET /api/v1/health | 200 HealthResponse；service=MeetTrace、status=ok、backend=ready、processing_ready=false；capabilities固定包含database/audio/vad/asr/speaker/summary，database在lifespan初始化且实际schema/FK校验通过时state=ready，audio在解码基础及runner可用时ready，否则not_ready；模型state=not_implemented，并带detail |
| GET /docs | 200 Swagger UI；展示实际路由，UI资源使用FastAPI默认CDN |
| GET /openapi.json | 200实际OpenAPI文档，paths包含health及第4步实际上传/查询路径；包含HealthResponse和公共ErrorResponse |

CapabilityStatus允许ready/not_ready/not_implemented，是未来组件就绪检查的扩展结构；第3步health实际检查SQLite schema、外键及连接；数据库不可用为not_ready，audio由第5步runner如实检查；模型/摘要仍not_implemented。health200表示基础服务存活，不表示会议处理可用。没有额外探针或模拟处理结果路由。

所有基础HTTP响应包含X-Request-ID。单个输入为1–64位字母数字/下划线/连字符且开头字母数字时沿用；其余生成req_加32位随机hex。错误body request_id与该头一致。404（未注册路径）和405返回invalid_request，405保留Allow；请求验证422返回invalid_request；意外500返回internal_error。HTTP异常其他合法码保留，4xx统一invalid_request、5xx统一internal_error，并按大小写无关白名单仅保留Allow、WWW-Authenticate、Proxy-Authenticate、Retry-After、Accept-Patch、Accept-Post、Cache-Control、Vary；旧实体metadata/framing及其余headers丢弃，Content-Type和正确Content-Length由JSONResponse生成，X-Request-ID由外层边界决定；不回显任意detail、input/body/ctx或异常堆栈。

当前入口默认127.0.0.1:8000，配置缺失/无效明确启动失败。运行命令、设置与日志/后台失败限制见[后端README](../SystemCode/backend/README.md)。业务接口状态见上表和第4步说明；上传/查询与第5步音频runner已运行，模型pipeline未实现。

第3步只增加内部SQLite/文件服务，不新增HTTP路由或公共字段。原始bytes保存为文件，解码前会议audio为空；公共AudioRecord只在解码后保存。版本CAS/history/文件失败恢复说明见后端README。

## 第4步已实现上传与常用查询

POST/GET meetings与GET detail/status/transcript/summary/audio复用既有1.0.0 DTO，不改19个公共schema、配置或样例。202上传只表示原文件和queued会议同一SQL事务已登记，第5步启动专用音频runner；尚未准备完成的detail/audio409。扩展名仅预筛，MIME不替代第5步验证。summary/retry与export见文末。

上传字段/接收边界、规范query整数、错误、Range和资源关闭细节见[后端README第4步](../SystemCode/backend/README.md)。file必须唯一且带filename，title/language最多一次且不允许未知字段；title缺省取filename，显式空/纯空白422，无title且filename>200需显式合法title。文件实际字节>200MiB为413；metadata/headers/boundary/overhead错误422，与文件限额分开。断流关闭spool，无Content-Length仍执行实际byte cap。

## 第5步音频准备

保持既有19 schema/config/样例不变，不新增HTTP路由。202后processing/audio真实解码并标准化；成功AudioRecord与processed内部pointer同事务保存，queued/vad等待后续模型，is_demo=false，audio_url仍original；失败failed/audio包含公开unsupported_audio、duration_exceeded或audio_decode_failed，statusGET200。健康audio为解码基础及runner真实ready/not_ready，processing_ready仍false。M4A仅支持自包含正常零起点AAC，复杂/非零起点编辑拒绝；完整格式/PTS/padding/样本rounding与ClipMap末端容差见后端README第5步。专用runner不生成转写、摘要或假处理结果。

列表offset额外受SQLite64位范围限制；所有query必须唯一且已声明，不支持的历史revision返回422。不存在会议为404 meeting_not_found。未有转写且任务failed为422 processing_failed；summary失败502、stale409。损坏数据/文件500且脱敏。

GET audio提供original，MIME由validated AudioRecord决定，单Range closed/open/suffix为206；超末尾end截断，无法满足或多区间416 JSON并附bytes */size。Content-Length是本次响应字节数（416则JSON字节数），Accept-Ranges: bytes用于200/206，Content-Range用于206/416。HEAD未实现返回405。原metadata headers不可污染JSON错误，只有416合法unsatisfied Content-Range可条件保留。OpenAPI仅展示实际路由/Range元数据。

## 第7步内部处理边界

19公共schema/config/样例保持不变。内部六服务契约与显式模拟CLI见[编排说明](../SystemCode/backend/meettrace_backend/pipeline/README.md)。全套服务版本记录在私有job，WordTimeline/TranscriptResult在同一事务发布到同目标revision，阶段预测先保存在已验证checkpoint。摘要失败保留转写，内部/CLI retry只运行summary并CAS当前转写及历史下一summary版本；新转写使旧摘要失效且历史仍可查。正常HTTP上传只做真实音频准备，health模型状态未改变；仅显式新建demo会议可产生清晰mock内容。当时没有新增HTTP retry/export路由；HTTP摘要重试见下节。

## HTTP 摘要重试

`POST /meetings/{meeting_id}/summary/retry` 已注册，复用既有 SummaryRetryRequest/AcceptedResponse，19 个公共 schema/config/样例不变。请求必须是 `application/json`，实际字节不超过 1024，严格校验（`"1"`、`1.0`、`true`、0、未知字段与 query 均 422 invalid_request）。

请求内同步 claim 内部 summary-only 任务，冲突当场返回；成功 202 带已进入 summary/processing 的状态，摘要服务在后台线程运行，不重跑音频模型。错误：会议不存在 404；无转写或服务器未接摘要服务 409 result_not_ready；revision 不是当前转写、任务已在运行或摘要已完成 409 version_conflict。每次 HTTP 请求使用新的内部 request key，失败或关停取消的尝试不阻塞下一次重试。关停时协作取消并等待后台任务，取消后状态可再次重试。

普通 `run.py` 不接任何摘要服务，所有重试为 409 result_not_ready，health 不变（summary 仍 not_implemented，processing_ready=false）。`run.py --demo-services` 仅在 DB/storage 均非默认生产路径时接入 `mock-*` 摘要服务，且只处理带 demo provenance 的会议；真实 LLM 摘要接入后由 C 提供 Services。

## HTTP 导出

`GET /meetings/{meeting_id}/export` 与 `GET /meetings/{meeting_id}/exports/{export_id}` 已注册，选择接口复用既有 ExportRequest/ExportResult，内部仍用完整 ExportDocument 校验。下载新增内部内容投影，19 个公共 schema/config/样例不变，无数据库迁移。

- 选择：query 只允许 `format`（json/txt）、`transcript_revision`（必需）和可选 `summary_revision`，各最多一次；版本必须是规范十进制正整数（`01`、`1.0`、空值、`null` 等 422 invalid_request）。`transcript_revision` 必须是当前转写；给出 `summary_revision` 时必须是当前已完成摘要。无转写或摘要尚未生成/失败为 409 result_not_ready；转写版本不是当前、摘要过期或版本不符为 409 version_conflict。缺省 `summary_revision` 只导出转写。
- 不可变下载：新 `export_id` 使用内容布局前缀，如 `readable-v1-json-t2-s1`、`readable-v1-txt-t2`，避免旧格式缓存复用。旧 `json-t2-s1`、`txt-t2` 链接仍按原始布局渲染；同一版本历史只增不改、同一链接字节不变，不生成或存储导出文件。摘要与转写版本不配对（validate_export 失败）、版本不存在或形式不规范均 404 meeting_not_found。
- 新下载内容：TXT 为 UTF-8 的说话人发言和摘要三节。JSON 为 `{transcript: [{speaker, text}], summary: {key_points: [text], decisions: [text], action_items: [{text, owner?, due_date?}]} }`；无选定摘要时 `summary` 为 null。已知同一说话人相邻片段合并，未知说话人各自保持 Unknown speaker。没有时间、音频资料、ID、revision、schema/model、quality、标记或来源引用；摘要本身有值的负责人/期限保留。demo 仍以 TXT 顶部说明或 JSON `notice` 明确 MOCK DATA，真实文档没有该说明。文件名为 `meettrace-readable.txt/json`。
- 网页始终附带当前已完成摘要，不再提供 Include summary；无当前摘要时明确显示仅转写。旧运行中的后端若返回旧布局链接，网页提示重启后端并拒绝下载，避免把全量元数据误当精简下载。
- 旧链接兼容：无前缀 JSON 仍为完整 ExportDocument，旧 TXT 仍含标题、会议 ID、录音时长、版本/model、时间、segment_id、标记和来源，原 filename 保持不变。在线转写/摘要查询不受下载投影影响，回听与来源审查仍使用完整数据。
