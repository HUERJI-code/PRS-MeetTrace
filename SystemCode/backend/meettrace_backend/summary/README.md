# C：摘要服务与来源检查

A 未发布的本地候选 CLI 禁用摘要；通用 TurnAdapter 显式注入需服务 version 与 provenance['summary']，RealAdapter 从服务 turn_provenance 读取身份；均独立校验 summary_revision。粗片段全部 needs_review，继续触发本服务 owner-null 防线。 参见[处理路线、调用前提与验证边界](../../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

已实现 `SummaryService(TranscriptResult, summary_revision, Context) -> SummaryResult`，
并通过显式 `--summary-services` 接入完整 HTTP 编排和摘要重试。默认关闭，与 `--model-services` 独立；
可只启用 HTTP 摘要模式，为数据库中已有真实转写重试摘要，无需加载语音模型。
用户选定 OpenAI `gpt-6-luna` 用于首轮验证；代码不硬编码供应商或模型默认值。
105.2秒有限真实样本已成功生成5条要点、0条决定和0条行动项，人工核查确认全部要点引用覆盖完整；仍有2处对含糊转写的轻微语义升格，不能宣称语义全面通过或完整摘要质量达标。凭据仅由用户 PyCharm 运行环境注入，agent不读取或记录凭据值。
结果契约保持原形状；HTTP 生命周期、进程限制和持久化由 A 集成，见[后端说明](../../README.md)。

## 行为

- 模型生成要点、决定、行动项及语境单元引用。私有输出每项只允许四个必填字段 `text/source_segment_ids/owner/due_date`；旧 `evidence/quote` 字段明确拒绝。服务生成 item_id 和结果版本，模型不能指定或覆盖会议/revision。
- 先按片段顺序构建私有连续语境单元，再按完整单元分块。句末 `.?!`（允许引号/括号）或明确说话人切换为边界；unknown 可延续已有语境，不用于确认身份。自然边界优先，不以短暂停顿推断一句话已经完整。
- 每单元最多24原片段，目标文本不超过2000字符、已知时间跨度不超过30秒（max(end)-min(start)）。单个合法原片段本身超过30秒或2000字符时保留完整文本并标记 `context_incomplete`，仍只受原有chunk JSON byte预算约束，不因窗口目标新增拒绝。长时间无标点发言使用连续滑动窗口，尾部最多重叠6片段且不超过上一窗口一半，保证前进；若重叠使下一大片段放不下则舍弃该重叠，避免产生纯重复窗口。窗口不跨自然边界/明确说话人切换。仅原有byte预算（复用安全错误 `summary_segment_too_large`）或chunk数量预算超限时，在首次请求前失败，保留转写。
- 模型仅可引用本块单元ID（使用首原片段ID），每条最多12单元、text最多2000字符。模型输入不暴露原片段映射；服务端校验单元存在、属于本块且唯一后，直接从原转写构造完整原文证据，并强制展开为全部原 `source_segment_ids`。公开输出继续使用原转写ID，不增加证据字段；单元不跨块切分。
- fallback 窗口带 `context_incomplete` 与相邻单元ID `context_neighbors`；单个超时长片段亦标记不完整，不能据此推断一句话已结束。提示要求依赖截断边缘的结论共同引用提供缺失条件的相邻单元；相邻单元不在本块时省略该结论。服务端不声称能判断语义是否依赖边缘；有界重叠无法保证覆盖任意长距离依赖。
- 该结构防线使选中的语境单元不能只附许可/动作而丢弃同单元条件、否定或宾语；不会把整个请求块无差别附为来源。单元内可能包含无关短语，跨单元/说话人的条件与事实蕴含仍需人工核查。
- 行动项 owner/due_date 没有明确证据时为空；非空值必须精确出现在至少一条所引用单元完整原文中。
  引用含 needs_review 的片段时，owner 清空，避免把不确定说话人强行认作负责人。
- 最终调用公共 validate_summary，绑定当前 meeting_id/transcript_revision。
  来源时间仍由转写查询，摘要不增加自造时间字段。
- 引用存在与原文证据真实，不等于结论获得语义支持。即使模型伪造结论但引用真实单元，也可能通过结构与来源检查；服务不提供自动语义蕴含或事实正确性保证，仍需人工核查。
- 空转写直接返回空数组，不调用模型。任何块失败都不返回部分摘要；由现有 pipeline 保留转写并记录摘要失败。

## 长文本与合并

按完整连续语境单元顺序分块，每块默认最多 12,000 UTF-8 bytes（单元 JSON，含原ID映射），最多 32 块。
说话人 JSON 最多 8,000 bytes，提示词、会议信息另有固定开销。
这里的 byte 预算不是模型 token 计数；选定供应商后须根据其上下文窗口调整。
单片段超限、总块数超限会在第一笔调用前报错，不丢弃尾部、不默默裁文字。

逐块摘要后，按类别与规范化后的相同文本去重，并合并来源 ID。
相同文本条目的负责人或期限不一致时设为 null；不同文本的矛盾保留为独立条目。
没有再调用一个全局汇总模型；措辞不同的语义重复可能保留，跨块上下文可能影响摘要质量。
后续人工评估应覆盖跨块决定、重复、冲突和录音末尾遗漏。

2026-10-28 完整会议复核后的提示约束：每项引用本身须支持事件是计划、尝试还是已执行，
不能借用未引用的后文证明执行；保持个别参与者/部分参与者/全组的主体范围，
保持 can/may/should/will 的可能性、建议与承诺强度。即使 owner=null，text 也必须遵守。
主体不明的 we 使用无主体的议题/计划表述，不替换成 group/team/participants/everyone；
提示包含原创通用措辞示例，不能视为会议事实。非关键损坏议程词组无需逐字引用并标为不清，保留可读实质内容即可。
可选建议留在要点，行动项要求明确任务承诺或同意。优先目标、约束、实质方案、未决问题及跟进，
每块通常0–3条简洁要点；这是软目标，不按数量截断重要内容。相关事实可在12单元引用上限内合并，
省略低价值闲聊、重复举例和无法解释的残句。保留现有精确去重与完整单元来源展开，不增加模型调用，
也不进行可能混淆不同事实的启发式语义合并。这些提示约束仍需真实摘要复核，离线测试不能证明语义达标。

## 可配置提供方

`ChatCompletion` 使用 HTTPS Chat Completions 形状的接口：messages、model、
response_format=json_object、max_completion_tokens。返回须有一个 choices、finish_reason=stop
和字符串 message.content；拒绝 refusal、截断、未知字段及无效摘要 JSON。
依据：[官方接口参考](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)。
兼容服务必须支持这些字段，不假设所有宣称兼容的服务均可直接使用。
没有默认供应商地址或默认模型；当前 HTTP 入口通过 `SummaryServiceConfig` 与 `create_app` 显式装配（见下文）。
独立低层调用可使用 `build_from_env()`，读取：

- `MEETTRACE_SUMMARY_ENDPOINT`：完整 HTTPS completion endpoint，不含 key/query。
- `MEETTRACE_SUMMARY_MODEL`：服务支持的模型名称，优先使用可固定的版本。
- `MEETTRACE_SUMMARY_API_KEY`：只在服务器环境设置，不入 Git、不放前端。
- `MEETTRACE_SUMMARY_REASONING_EFFORT`：可选，未配置时不发送此字段且保留旧 provider identity；显式值进入版本身份，不按模型名自动推断。

代码不自动读取 .env 文件；由部署环境或启动器注入。不要在日志或聊天中粘贴密钥。
版本标识由模型配置、提示词、结构、分块策略与预算计算，不包含密钥。
更换供应商或模型配置会改变 service.version；供应商可变模型别名仍可能改变实际行为。

默认每块最多 2 次尝试，每次输出上限 2,500 tokens；429、500、502、503、504 和网络传输错误有限重试。
400/401/403/重定向等错误不重试；错误信息不包含 key、响应正文或转写。
请求不跟随重定向，不把凭据转发到另一地址。响应最多 256,000 bytes。
最多 32*2=64 次 HTTP 尝试（还受整体 deadline 限制），不等同于实际费用预算。
重试超时请求可能重复计费；真实启用前须确认模型、预算与数据发送范围。

OpenAI 首轮示例使用完整 endpoint `https://api.openai.com/v1/chat/completions`、模型 `gpt-6-luna`，
并显式设置 `reasoning_effort=none`。该模型支持 Chat Completions；reasoning 取值和默认值见
[官方模型说明](https://developers.openai.com/api/docs/models/gpt-6-luna)。
`max_completion_tokens` 是包含 reasoning 的总生成上限，不能视为可见 JSON 长度或实际费用保证。
服务通用配置接受官方接口的 effort 名称；各模型实际支持的子集由提供方决定，未支持字段会明确失败，不自动重试另一配置。

Context 提供协作式取消/deadline；HTTP 超时最多 15 秒且受剩余 deadline 限制。
阻塞网络读取不能被 stop 立即强杀，取消通常在读取返回或超时后的检查点生效。
可通过直接构造 ChatCompletion / GroundedSummaryService 调整尝试数、输出上限和块预算。

## 显式 HTTP 装配与预算

`SummaryServiceConfig` 为不含密钥的冻结配置，可序列化给 worker；endpoint、model、reasoning 和预算均以该配置为准，
运行中环境变量的 endpoint/model 改动不会重定向已有任务。只有 API key 在子进程执行摘要阶段时从环境读取。
版本由 C 的 provider/提示词/schema/分块身份及 HTTP deadline 政策计算；更换 key 不改变版本。
key 不写入配置、CLI 参数、数据库、日志或文档文件，也不自动读取 `.env`。

| 环境变量（均以 `MEETTRACE_SUMMARY_` 开头） | 默认 | 范围/含义 |
| --- | --- | --- |
| `SERVICES` | `false` | 显式 `true` 或 `--summary-services` 启用 |
| `ENDPOINT` / `MODEL` | 无 | 启用时必须配置 |
| `TIMEOUT_SECONDS` | `120` | 有限正数，最多21600秒 |
| `ATTEMPTS` | `2` | 每块1–3次 |
| `MAX_COMPLETION_TOKENS` | `2500` | 每次128–8000 tokens，包含 reasoning |
| `CHUNK_BYTES` | `12000` | 每块512–48000 UTF-8 bytes |
| `MAX_CHUNKS` | `32` | 1–64块，超限在第一笔调用前失败 |
| `REASONING_EFFORT` | 不发送 | 可显式设 `none`；不会自动选择 |

配置对象的 `budget_manifest()` 给出尝试/输出请求上界、输入与响应字节界限及 deadline。
默认最多64次 HTTP 尝试、请求总生成上限160000 tokens，实际仍受 deadline 和输入块数约束；这些是工程限制，**不是费用上限保证**。
120秒包含等待数据库级 `summary_calls` gate 和请求处理；完整任务还受剩余模型 job deadline 限制。
同一数据库的 full/显式 retry 摘要序列共用 gate，不并行发送；不同数据库没有全局费用协调。

先通过受信的服务器环境或安全会话注入 `MEETTRACE_SUMMARY_API_KEY`，不要把真实 key 写进以下命令或文件。以下仅设置非秘密配置：

```powershell
$env:MEETTRACE_SUMMARY_ENDPOINT='https://api.openai.com/v1/chat/completions'
$env:MEETTRACE_SUMMARY_MODEL='gpt-6-luna'
$env:MEETTRACE_SUMMARY_REASONING_EFFORT='none'
$env:MEETTRACE_SUMMARY_ATTEMPTS='1' # 首轮短样本验证的明确单次尝试
.venv/Scripts/python.exe SystemCode/backend/run.py --summary-services
# 同时处理新上传录音：添加 --model-services
```

配置 ready 只表示本地 endpoint/model/key 及 worker 具备启动条件，不检查 provider 连通性、账户额度或生成质量；启动不发网络探针。
完整编排先原子发布转写再调用摘要；缺失/失效 key、超时、取消或坏引用不会撤销转写。
失败后 `POST /api/v1/meetings/{meeting_id}/summary/retry` 使用原有 `transcript_revision` 请求体，产生新的显式 retry；
未启用/未就绪为409。关停或崩溃后的收费调用不自动重放，需新的显式请求。
已有当前成功摘要的 completed 会议不接受 retry（409 version_conflict）；该接口用于没有当前摘要的已有转写。
提示或配置修改后须重启后端才能加载新服务版本。要评估新的完整流程，可重新上传原音频创建新会议，
保存旧会议/转写作对照；这会重新执行语音流程，不会修改旧会议的转写。

## A/B 接入

现有后端依赖已包含固定 httpx/httpcore/certifi；不增加第二套后端。
当前 HTTP 推荐传入冻结运行配置，由应用管理独立 worker、数据库调用 gate 和终止/恢复：

```python
from meettrace_backend import create_app
from meettrace_backend.processing.config import ModelServiceConfig
from meettrace_backend.summary.config import SummaryServiceConfig

summaries = SummaryServiceConfig.from_environment(enabled=True)
app = create_app(model_config=ModelServiceConfig.from_environment(enabled=True),
                 summary_config=summaries)
# 仅为已有真实转写提供 HTTP 摘要重试、不加载语音模型：
# app = create_app(model_config=ModelServiceConfig.from_environment(enabled=False),
#                  summary_config=summaries)
```

不要用 `create_app(summary_services=...)` 接入当前真实 HTTP 摘要：该旧注入入口用于独立/模拟线程路径，
不提供本次独立摘要 worker 和 `summary_calls` gate，且不能与上述显式真实模式混用。
`build_from_env()`、直接构造 `ChatCompletion` / `GroundedSummaryService` 或手动替换 `Services.summary`
仍可用于独立工具/低层内部调用；调用方自行提供 Context 和资源边界，不代表具备 HTTP 的进程隔离、并发 gate 或崩溃恢复。
摘要结果和版本竞态通过已有 pipeline 存储；不能将真实版本混入 `demo=True` / mock 服务。

## 显式独立运行

设置上述环境变量后，以下命令会向选定服务发送转写并可能产生费用；示例本身不是执行记录。
输入为公共 TranscriptResult JSON，最多 5 MiB，路径按当前目录解析。

```bash
python SystemCode/backend/run_summary.py --transcript Dataset/example-transcript.json --summary-revision 1
```

stdout 返回公共 SummaryResult；失败退出码 2；默认整体 timeout 120 秒。
该入口只生成结果，不写数据库；线上摘要 revision 必须由现有 pipeline 分配。

## 验证与剩余质量验收

```bash
python -m pytest SystemCode/tests/test_summary_service.py -q
```

测试使用原创合成转写和 httpx.MockTransport，覆盖版本、服务端来源映射、未知负责人、分块尾部、
重复/冲突、输入预算、取消、HTTP 重试、错误脱敏、截断响应和缺失配置。
HTTP 配置、独立 worker、并发 gate 与失败保留转写的离线验证见后端测试。
真实 `gpt-6-luna` / reasoning `none` 已通过多个短样本功能验证，仍需完整会议人工质量验收。以下是早期有限真实样本记录，非全部当前版本的结论。该样本版本为 `summary-http-v1-ab1b434fc300200ee61a8304`。全部5条要点来源覆盖完整，首条及预算条目获得充分支持；仍有两处将疑问/提议或话题转移表述得过于确定。损坏或含糊转写应保留不确定性，不补缺失词、不推出采纳或弃用；提示约束不是自动语义保证，实际输出仍需人工核查。


2026-10-28 引用语境修复：服务版本身份纳入单元边界、重叠/预算政策与服务端原文证据协议；不增加额外的模型校验请求类型，重叠可能改变分块数，所有窗口仍受原 chunk/call/deadline 上限约束。单元元数据聚合 needs_review/uncertain/overlap；组合单元不合成时间，引用中任一 needs_review 仍强制 owner=null。完整单元引用不能保证模型结论获得语义支持，特别是跨单元条件、决定/建议与矛盾；实际输出仍须人工核查，不声明自动事实正确性。


摘要失败的公开 `error.code` 保持 `summary_failed`。full 与 summary-only 路径只把白名单中的固定 `SummaryFailure` 分类写入 `error.details.reason`：输入预算、provider 拒绝/不可用、响应过大/截断/结构异常，以及摘要输出的 shape/refs/fields 校验失败（历史quote分类仍可识别）。未知异常或任意文本均不进入 reason；不记录 provider 原始响应、转写、凭据或 traceback。该诊断不自动重放收费请求，也不解释未保留 reason 的历史失败。


Pydantic shape 诊断仅映射固定错误类型，不公开位置、输入值或校验正文。
