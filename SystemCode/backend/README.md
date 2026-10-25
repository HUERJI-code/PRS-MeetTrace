# 共用后端：内部编排与显式模拟（第7步）

A/B/C 独立模型服务已交付，普通 HTTP 仍停 queued/vad。A turn/segment 候选代码未发布，仅在现有本地实现工作区写 Dataset，不接 DB/HTTP。 参见[处理路线、调用前提与验证边界](../../Miscellaneous/A_PROCESSING_ROUTES.md)。

第5步在下述基础服务之上增加真实音频准备；第3/4步段落描述存储与HTTP边界，不代表模型推理已实现。

一套 `create_app()` FastAPI 工厂已实现健康检查、OpenAPI/文档、配置启动校验、公共错误响应、请求ID和日志。当前实际提供health/docs/OpenAPI、上传/列表/详情/状态/转写/摘要查询及有条件的原录音读取。SQLite/文件与版本存储已接入；真实音频解码/标准化及专用runner已实现；第7步已实现显式内部pipeline、服务契约与独立摘要retry及模拟CLI；HTTP摘要retry已注册；HTTP JSON/TXT导出已实现；真实模型尚未接入普通 HTTP 生命周期。正常上传不会返回模拟成功结果。

## 安装与启动

支持有固定av/numpy二进制wheel的Windows/Linux平台；CI与项目基线为Python **3.11**。其他Python版本/架构须先核对wheel兼容，不能假定任意3.11+可用。从仓库根创建项目环境（不安装到全局）：

```bash
python -m venv .venv
```

Windows PowerShell：

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py
```

Linux 激活 `.venv/bin/activate` 后执行同一安装和启动命令。默认仅绑定 `127.0.0.1:8000`；`--port 8001` 可换本地端口，不提供外网绑定选项。按 Ctrl+C 停止。

- 健康检查：`http://127.0.0.1:8000/api/v1/health`
- Swagger UI：`http://127.0.0.1:8000/docs`
- 实际 OpenAPI：`http://127.0.0.1:8000/openapi.json`

健康检查返回 `backend=ready`、`processing_ready=false`，database在实际连接/schema可用时为ready，audio在解码库/进程身份与活跃runner可用时ready，否则not_ready；vad/asr/speaker/summary为not_implemented。这表示基础服务存活，不表示会议处理可用。文档 UI 的前端资源使用 FastAPI 默认 CDN；读取 `/openapi.json` 或 health 无需外网。

## 配置与日志

默认配置由源码路径定位[项目配置](../config/project.example.json)，与调用者 cwd 无关。入口脚本也可从其他目录用绝对路径运行。可选环境变量见[脱敏示例](.env.example)；不自动加载 `.env`。

```powershell
$env:MEETTRACE_CONFIG_PATH='SystemCode/config/project.example.json'
$env:MEETTRACE_LOG_LEVEL='INFO'
python SystemCode/backend/run.py
```

相对配置路径始终以仓库根解析，绝对路径也支持。日志级别只接受 DEBUG/INFO/WARNING/ERROR，缺省 INFO。空路径/非法级别、文件缺失/不可读、JSON或公共字段不合法都明确拒绝启动；错误只说明原因类别，不输出输入值、路径、秘密或堆栈。没有配置失败回退；公共配置通过后，lifespan初始化数据库/文件存储。

每个 HTTP 请求响应带 `X-Request-ID`。唯一传入值为1–64字符，开头字母数字，后续字母数字/下划线/连字符则沿用；缺失、重复或不合法生成 `req_` 加32位随机十六进制。错误body的 request_id 与响应头一致。请求ID只用于关联日志，不代表认证或幂等。

应用每实例独立logger，不修改root logger；JSON日志含方法、匹配的路由模板、状态、耗时和request_id。未知路由使用 `<unmatched>`，避免把路径参数或查询凭据写入日志。日志不记录body/authorization/header全集/原始异常/堆栈。入口关闭Uvicorn默认access log（其包含查询字符串），服务器异常日志过滤为安全通用消息。嵌入其他ASGI服务器时须同样禁用原始URL access logs；标准受支持启动方式为本文件命令。

统一 ErrorResponse 用于422请求校验、HTTP异常（包括404/405）及500意外异常，不回显ValidationError中的input/body/ctx或HTTPException.detail。HTTP异常头按不区分大小写的白名单保留Allow、WWW-Authenticate、Proxy-Authenticate、Retry-After、Accept-Patch、Accept-Post、Cache-Control、Vary；其余头丢弃。原实体metadata（Content-Type/Length/Encoding/Range、ETag/Last-Modified等）及Transfer-Encoding/Trailer等framing不得沿用到新JSON错误body。JSONResponse决定正确JSON类型与字节长度，X-Request-ID由边界统一生成/覆盖。路由未实现返回404 invalid_request，不能误报为已经查询到会议。HTTP码保留真实语义。

意外异常在尚未开始响应时返回500。Starlette在生成500后会再次抛出原始异常，外层边界阻止其进入服务器的原始堆栈日志。已开始的流式响应/后台任务失败无法撤回先前状态；记录request_failed并传播安全异常，不伪装为任务完成。这不是处理工作流或任务队列实现。

## B/C 对接与验证

通过 `from meettrace_backend import create_app` 获取同一个应用，用 `app.include_router(router)` 注册后续路由，不另建应用。已验证配置位于 `app.state.public_config`，请求ID位于 `request.state.request_id`。探针/错误测试路由只存在tests。当前repository/files已接入lifespan并提供内部存储；音频runner已接入lifespan；模型/摘要服务与资源按后续模块实现。

公共 DTO 使用 `meettrace_contracts`；摘要调用 `validate_summary`，导出调用 `validate_export`。既有DTO/配置保持1.0.0；新增HealthResponse单独使用1.1.0，OpenAPI info.version=1.1.0。类型结构schema与Python跨对象校验边界见[契约](../../Miscellaneous/API_CONTRACT.md)。

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests -q
# Set PYTHONPATH=SystemCode/backend in the current shell before regeneration.
python -m meettrace_contracts.schema
python -m meettrace_contracts.examples
```

测试保留83项第1步契约校验，新增基础HTTP/配置/日志/关联ID、既有1.0.0结构hash回归与真实uvicorn进程跨cwd烟测。测试只用127.0.0.1，烟测退出时停止子进程，不下载音频/模型、不调用收费 API。CI依赖包含固定runtime与TestClient依赖；不允许零测试。Windows沙箱若阻止asyncio本地socketpair，需要授予测试进程本地网络执行权限；临时目录不可写时把TEMP/TMP指向自己的可写目录。

## 第3步：SQLite与文件存储

启动生命周期现建立标准库sqlite3连接、按序迁移并打开内部Repository/FileStore；退出关闭连接。工厂create_app本身只验证配置路径，不创建资源；必须执行ASGI lifespan才能提供数据库能力。health的database在真实schema/FK检查通过时为ready，损坏或关闭则not_ready；audio由第5步runner检查；VAD/ASR/speaker/summary仍not_implemented，processing_ready仍false。新增存储不改变1.0.0公共DTO、配置和1.1.0 health结构。

默认位置（均以仓库根解析并被Git忽略）：

```text
Dataset/runtime/meettrace.sqlite3
Dataset/runtime/meetings/.owner
Dataset/runtime/meetings/{meeting_id}/original/{server_uuid}.bin
Dataset/runtime/meetings/{meeting_id}/processed/{server_uuid}.bin
Dataset/runtime/meetings/{meeting_id}/exports/{server_uuid}.bin
```

可设置MEETTRACE_DATABASE_PATH和MEETTRACE_STORAGE_PATH，相对路径始终以仓库根解析。数据库不能放在meetings root内部；路径中的已有symlink/Windows junction/reparse point拒绝。空/非法路径、未知/未来DB版本、无版本非空库、残缺或改变DDL的伪版本库、root所有权冲突均安全失败，不重置已有库。运行目录需由服务独占管理；不支持另一个本地进程恶意替换目录/链接的权限边界，不把用户原filename用于任何真实路径。数据库与存储root互相绑定，换位置/恢复备份需离线迁移与重新核对所有权，不能直接改一个路径绕过校验。

内部入口为app.state.repository和app.state.files（仅lifespan内），B/C无需单独连接SQLite。Repository支持create_meeting/get_meeting/list_meetings、save_audio、save_status/get_status和save_result/get_result。FileStore支持save_file/get_file/open_file/reconcile。第4步已将上传/常用查询接到这些内部方法；第5步音频模块及后续模块使用内部服务。

```python
import io
meeting_id, status = app.state.files.create_uploaded("Meeting", "client-original.wav", io.BytesIO(valid_wav_bytes))
# Atomically register a real original file and queued meeting; the audio runner prepares it.
status = app.state.repository.get_status(meeting_id)
# Wait for runner status.stage == 'vad'; then read the saved immutable audio:
# audio = app.state.repository.get_meeting(meeting_id)['audio']
# Later model modules save_result(...); do not call save_audio again.
# Version writes require the exact current transcript AND summary revision, or None.
app.state.repository.save_result("transcript", transcript,
    expected_transcript=None, expected_summary=None)
```

raw会议记录含ID/title/原filename/时区ISO8601 created_at/ProcessingStatus；解码前audio为None，不伪造duration、采样率或AudioRecord。分页按created_at降序、meeting_id按二进制升序；ID格式采用公共校验并拒绝Windows保留设备名/大小写重复。文件DB记录仅file_id、meeting_id、kind、相对路径、大小和SHA256；音频字节不作为SQLite BLOB。

原始文件每会议一个且不可覆盖；processed/exports可保存多个UUID产物。所有临时/最终真实文件名由服务器生成，original_filename仅元数据。save_file按最多64KiB读取，默认/最大200MiB，空文件和超限拒绝；允许调用方选择更小max_bytes。先独占创建临时文件、flush/fsync，再同文件系统硬链接发布（需支持hard link，不支持则明确失败），之后DB登记；不使用replace覆盖。读取核验路径归属、文件大小/哈希，拒绝跨会议读取或损坏metadata。

SQLite当前schema version=3（第5步v2新增audio_jobs/normalized_audio，第7步v3新增pipeline/demo/checkpoint，有序保留v1/v2数据），用PRAGMA user_version标记，逐条execute迁移及版本更新在同一事务，不使用隐式提交的executescript。外键/唯一约束、BEGIN IMMEDIATE写事务与10秒busy timeout保证初始化/写版本互斥；读事务保持一致快照。实现选择依据：[Python sqlite3事务文档](https://docs.python.org/3.11/library/sqlite3.html)、[SQLite事务说明](https://www.sqlite.org/lang_transaction.html)。写入可能因锁超时失败，不静默覆盖或无限等待。

result种类为transcript/summary/vad/words/speaker，payload为经公共Pydantic验证的JSON TEXT。save/read核验会议ID和原录音duration；AudioRecord还核验title、original_filename、原文件字节数及服务器推导audio_url。转写revision严格递增且不可覆盖，新转写与current pointer/status同事务保存；旧摘要保留历史但current清空、summary_status=stale。摘要revision按历史单调递增，必须绑定当前转写并验证来源；get_result指定revision可读历史，当前查询拒绝旧摘要。save_status也要求当前版本CAS；摘要失败状态保留转写。Repository不含自动模型处理、重试或模型任务编排；音频准备由第5步runner承担。

文件系统和SQLite**不是同一事务**。每次写文件/发布/DB登记及reconcile共享同一SQLite写锁，恢复不会删除另一连接正在写入的文件。普通异常回滚DB并仅清理本次成功创建的临时/新文件；UUID碰撞不会删除既有文件。进程崩溃可能留下.part或已发布但未登记的.bin。启动和显式reconcile只在已核对root所有权且拿到DB写锁后，清理服务器命名空间中的未登记.part/UUID.bin；保留未知命名文件。已有登记文件丢失/损坏则拒绝启动/读取，不删除DB记录；需停止所有实例、恢复匹配文件/DB备份并核对哈希。硬件掉电持久性、网络文件系统和服务目录外部恶意并发修改不在首版保证内；没有宣称跨系统全原子。

测试新增重启/真实字节哈希/无BLOB、迁移回滚/并发、版本CAS与历史、错误引用/坏JSON、分页tie、文件失败/碰撞/恢复、隔离和路径链接、lifespan及真实CLI启动失败脱敏。Windows无symlink权限时该实测跳过，Linux CI执行；既有18模型schema hash保持。所有DB和小文件测试使用临时位置；现有真实run.py烟测显式覆盖DB/storage路径，不写默认Dataset。

## 第4步：实际上传与查询HTTP

现在实现POST/GET `/api/v1/meetings`，以及GET `/{meeting_id}`、`/status`、`/transcript`、`/summary`、`/audio`。摘要retry与export见下文；第5步专用音频runner已实现，真实模型 pipeline/LLM 尚未接入普通 HTTP 生命周期。上传202表示原文件+会议记录同一SQL事务登记queued，随后异步准备音频。health.processing_ready=false，模型能力仍not_implemented。

```bash
curl -F "file=@small-meeting.wav" -F "language=en" -F "title=Meeting demo" http://127.0.0.1:8000/api/v1/meetings
curl "http://127.0.0.1:8000/api/v1/meetings?offset=0&limit=20"
curl http://127.0.0.1:8000/api/v1/meetings/RETURNED_ID/status
```

multipart必须恰好一个带filename的file；只允许另有title/language，各最多一次。language缺省en且仅支持en；title缺省用原filename，显式空字符串/纯空白拒绝422。filename最多255字符、非空、不含控制字符；若未传title且filename超过200字符，返回422，C须提交一个合法显式title，不能静默截断。原filename只作为metadata存储。WAV/FLAC/MP3/M4A扩展名大小写无关预筛；声明MIME不证明真实格式，字节是否有效及通道/时长验证留给第5步。

接收期间实际file内容上限200MiB，超限413 upload_too_large，不信Content-Length，也支持无长度/chunked接收；普通multipart开销不计入文件限额。独立防护：累计非file overhead最多32KiB、每个文本字段4KiB、每part headers8KiB/16个、boundary1–70个ASCII字符、Content-Type头512字符；结构/重复/未知字段、空文件、头/文本/overhead超限、坏boundary/截断返回422 invalid_request，扩展名415 unsupported_audio。必须识别结束boundary；流断开时关闭所有临时spool，断连本身不能保证客户端收到响应。内部测试可通过私有factory参数注入更小cap，不提供HTTP或环境修改生产上限的入口。

有界parser按最多64KiB片段解析，在callback中先计实际文件bytes再spool，防止先落任意大文件再拒绝。默认内存spool最多1MiB，其余受file cap限制落临时磁盘；验证/解析失败、取消及完成都关闭spool。临时副本与最终存储可能同时存在，200MiB合法上传需要足够本地临时/存储空间。阻塞SQLite/fs/hash工作在threadpool，事件循环不执行200MiB拷贝。普通失败回滚meeting+file登记并只清本次文件/空目录；SQLite与文件系统崩溃边界仍采用第3步恢复，不宣称完全原子。

查询仅接受声明参数。offset/limit是规范十进制整数（0或非零开头正整数，不接受符号/前导零/空格），offset最多SQLite有符号64位上限，limit1–100；重复和未知query422。详情/状态/结果/音频不接受任何query，历史revision参数422。path ID使用公共校验并拒绝设备名；不存在ID404 meeting_not_found，路由本身未注册仍foundation404 invalid_request。列表total/排序/每项processing由一次read snapshot与bulk joins返回，不混并发版本；详情通过MeetingDetail校验。

未解码时详情和audio409 result_not_ready；status仍200 queued。没有当前转写时transcript409，若任务failed则422 processing_failed；summary未生成409、失败502 summary_failed、过期409 version_conflict。摘要失败仍可读转写；已有/静音结果来自内部保存DTO，HTTP不会自动生成或返回模拟结果。损坏DB/file500 internal_error且消息/日志脱敏，API不返回实际storage路径。

原录音audio只在已存validated AudioRecord后可读，返回original文件；MIME由实际AudioRecord.format决定（audio/wav、audio/flac、audio/mpeg、audio/mp4）。每次响应前核验归属、大小和SHA256，失败在发送头前返回500。无Range为200，单bytes=start-end/start-/-suffix为206，返回正确Content-Length、Accept-Ranges: bytes和Content-Range。end超过文件长度会截到最后一字节，suffix超过长度返回全文件206。多Range/多头、非法或不满足范围416公共JSON错误并附Content-Range: bytes */size；JSON长度/类型由JSONResponse决定，不透传旧encoding/framing。Range不重置音频时间轴。仅GET支持，HEAD405；FD在响应ASGI生命周期finally关闭，包含发送头之前、途中异常及取消。

OpenAPI声明真实multipart请求、公开错误和音频Range/response headers；19个公共schema/config/模拟样例保持不变。测试覆盖真实multipart与ASGI receive早终止/关闭、正常失败rollback、多会议与版本状态、字节/MIME/Range、corruption、日志和真实run.py上传→status/list→停服→同DB重启可查询。所有测试用tmp小文件，不写默认Dataset或留下服务。

## 第5步：真实音频准备

固定运行依赖为PyAV **18.1.0**、NumPy **2.3.4**；PyAV平台wheel自带FFmpeg库，不使用系统ffmpeg/ffprobe、不在启动时下载软件或模型。参见[PyAV v18.1.0安装说明](https://github.com/PyAV-Org/PyAV/blob/v18.1.0/docs/overview/installation.rst)。受支持平台为Windows/Linux，项目验证基线Python3.11；其他Python/架构必须有这些固定版本的wheel。进程身份查询不可用、库缺失或平台不支持时audio=not_ready，会议保留queued，不伪造成功；vad/asr/speaker/summary仍not_implemented、processing_ready=false。

输入通过真实magic/结构预筛后使用限定demuxer、禁用外部协议，以本次已验证original文件句柄打开。仅支持单音频流、无视频/其他流，1/2通道、8–96kHz。WAV为RIFF/RIFX PCM u8/s16/s24/s32（不支持RF64或浮点WAV）；FLAC为FLAC；MP3为非free-format Layer III；M4A为自包含AAC。M4A外部dref、前置empty edit、多段edit、非1倍速edit或超过一输入采样点的非零presentation起点明确拒绝unsupported_audio，**不保证所有AAC编辑容器兼容**。HLS/concat/URL/伪wav playlist在打开解码器前拒绝。扩展名/MIME只用于上传预筛，AudioRecord.format采用实际探测格式。

完整解码校验帧/包是否损坏、真实流参数和总时长，不仅信container duration。WAV/FLAC可用样本计数须与解码一致；未知FLAC时长使用实际全帧计数。MP3正常codec priming映射到播放时间0；AAC尾部padding仅在解码包末端与声明presentation样本数一致、尾差不超过1024原采样点时裁掉；不能仅凭短duration头截断坏媒体。有效PTS内部间隙保留等长零样本，不能直接拼帧；超过一采样点的重叠或不支持时间编辑拒绝。3600秒上限按整个原presentation时间轴执行，包含间隙，不裁前导/内部静音。

输出固定16kHz、mono、PCM16 WAV。stereo先转换为浮点后两通道算术平均，再重采样；不增益、不去噪、不静音裁剪。原duration=原时间轴采样点/原采样率。目标样本数按floor(n*16000/sr+0.5)、最少1点；重采样滤波尾部零扩展仅用于获取边界样本，不延长原时间轴。内部`PreparedAudio`交叉验证计数/时长，`ClipMap`只加裁剪offset；量化末端允许最多1个标准采样点并钳制到原duration，绝不全轴缩放。读取`app.state.audio_runner.normalized(id)`返回内部file metadata与PreparedAudio，重新校验原AudioRecord、processed归属、hash及真实WAV头/计数；可写路径不会进入公共HTTP DTO。

POST202后专用runner将状态推进processing/audio；成功原子登记AudioRecord、processed文件、normalized pointer与queued/vad状态，等待后续VAD。audio_url仍读取不可变original字节，is_demo=false。失败保存failed/audio与unsupported_audio、duration_exceeded或audio_decode_failed；statusGET仍200，202不回溯修改。无假转写/摘要，无失败自动retry；后续完整编排另行实现。

SQLite schema v2有序迁移新增audio_jobs/normalized_audio，保留v1会议、文件与结果历史。每个DB同时最多1个audio attempt；短事务领取/发布，完整解码不持有DB写锁。token、PID及进程创建stamp共同标识所有权，过期lease不能抢占仍活跃的owner；Linux zombie视为死，重启恢复死owner。发布还校验token/阶段/旧结果，避免覆盖后来阶段。只为已有original DB登记且符合upload/audio排队状态的会议领取；内部raw会议等待文件登记，已登记但实际文件缺失/损坏则失败。推荐上面的原子create_uploaded，不将原filename拼接文件路径。

子进程限时120秒、内存512MiB，输出上限115200044字节（最大PCM16数据+44字节WAV头）；Linux另限CPU125秒并设置父进程死亡终止，WindowsJob覆盖venv启动器与真实Python两进程并随owner关闭终止。输入仍限200MiB；限制实际解码/输出，原文件、工作副本和最终输出需要足够本地磁盘。工作目录`.audio_work/{attempt_token}/normalized.wav`属于本次attempt，失败仅清本次产物。停止取消子进程并等待关闭句柄，尚未完成attempt回queued/audio；重启恢复旧queued，已有prepared不重复发布。启动恢复在SQLite写锁下保留活owner工作目录，仅清已确认无owner的标准临时内容，未知内容保留人工核查。文件发布/SQLite不宣称跨系统全原子，仍遵循第3步恢复边界。

测试现场生成小型WAV/FLAC/MP3/M4A，不下载媒体。真实4格式mono/stereo/前导静音、脉冲位置、AAC padding、采样率与平均降混、截断/流限制、子进程失败、独立DB连接领取、迁移rollback及默认run.py跨cwd上传/重启复用normalized均离线验证；Linux CI不能因缺codec跳过这些测试。19个公共schema/config/样例保持原样。

## 第7步：内部编排与显式模拟

[完整对接与运行说明](meettrace_backend/pipeline/README.md)提供六阶段严格服务契约、原秒时间轴、内部全套版本/checkpoint、短事务owner/CAS fencing、完整转写bundle发布与摘要单独重试。明确模拟CLI默认使用独立Dataset/demo DB/storage和新建合成音频，先登记demo provenance再真实解码；is_demo=true且mock-*版本/文本。正常HTTP上传保持is_demo=false、queued/vad；无模型lifespan runner，health.processing_ready=false。19公共schema/config/样例不变；当时HTTP summary/retry/export未增加，摘要retry见下节。上文第3–6步段落为历史实现边界，当前内部pipeline能力以第7步说明为准。

## HTTP 摘要重试

`POST /api/v1/meetings/{meeting_id}/summary/retry` 由 `summary_retry.SummaryRetries` 处理：请求内通过 `Pipeline.claim_summary` 同步校验并取得任务，`Pipeline.finish_summary` 在非 daemon 后台线程运行；CLI 的 `retry_summary` 仍是两者的同步组合，行为不变。lifespan 关停时先协作取消并等待摘要线程，再关闭音频 runner 和数据库。错误码与请求限制见[接口契约](../../Miscellaneous/API_CONTRACT.md)末节。

普通启动没有摘要服务，重试返回 409 result_not_ready。用模拟摘要在本地联调时显式开启，DB/storage 必须是独立的非默认路径：

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
python SystemCode/backend/run.py --port 8000 --demo-services
```

`create_app(summary_services=...)` 是接入真实摘要服务的位置；模拟 Services 只处理带 demo provenance 的会议。

## HTTP 导出

`GET /api/v1/meetings/{meeting_id}/export` 校验所请求的是当前转写（及当前已完成摘要）并返回 `ExportResult`；`download_url` 指向 `/exports/{export_id}`。转换器在 `meettrace_backend/exports/`（C 负责的导出内容，A 的路由只做参数与错误映射）：`select_export` 选择版本，`load_export` 从结果历史读取指定版本、`validate_export` 配对检查后渲染 JSON `ExportDocument` 或 UTF-8 文本。export_id 只由格式和版本组成，历史只增不改，所以链接不可变且不需要导出文件或迁移。完整参数、错误与文本内容见[接口契约](../../Miscellaneous/API_CONTRACT.md)末节。
