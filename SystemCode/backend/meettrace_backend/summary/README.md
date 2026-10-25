# C：摘要服务与来源检查

A 未发布的本地候选 CLI 禁用摘要；通用 TurnAdapter 显式注入需服务 version 与 provenance['summary']，RealAdapter 从服务 turn_provenance 读取身份；均独立校验 summary_revision。粗片段全部 needs_review，继续触发本服务 owner-null 防线。 参见[处理路线、调用前提与验证边界](../../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

已实现独立 `SummaryService(TranscriptResult, summary_revision, Context) -> SummaryResult`，
可供 A 的完整编排和 B 的摘要重试调用。当前仅完成离线验证，未选定供应商、未配置凭据、未发起收费调用。
公共 schema、数据库、HTTP 路由和默认 health 保持不变；完整应用接入由 A 统筹。

## 行为

- 模型生成要点、决定、行动项及证据摘录。服务生成 item_id 和结果版本，模型不能指定或覆盖会议/revision。
- 每个引用必须存在于此次调用的转写块，且对应的 evidence.quote 必须是原片段中的非空原文。
- 行动项 owner/due_date 没有明确证据时为空；非空值必须出现在至少一条引用证据中。
  引用含 needs_review 的片段时，owner 清空，避免把不确定说话人强行认作负责人。
- 最终调用公共 validate_summary，绑定当前 meeting_id/transcript_revision。
  来源时间仍由转写查询，摘要不增加自造时间字段。
- 引用存在与摘录真实，不等于摘录足以支持结论。没有自动事实正确性保证，仍需人工核查。
- 空转写直接返回空数组，不调用模型。任何块失败都不返回部分摘要；由现有 pipeline 保留转写并记录摘要失败。

## 长文本与合并

按完整片段顺序分块，每块默认最多 12,000 UTF-8 bytes（片段 JSON），最多 32 块。
说话人 JSON 最多 8,000 bytes，提示词、会议信息另有固定开销。
这里的 byte 预算不是模型 token 计数；选定供应商后须根据其上下文窗口调整。
单片段超限、总块数超限会在第一笔调用前报错，不丢弃尾部、不默默裁文字。

逐块摘要后，按类别与规范化后的相同文本去重，并合并来源 ID。
相同文本条目的负责人或期限不一致时设为 null；不同文本的矛盾保留为独立条目。
没有再调用一个全局汇总模型；措辞不同的语义重复可能保留，跨块上下文可能影响摘要质量。
后续人工评估应覆盖跨块决定、重复、冲突和录音末尾遗漏。

## 可配置提供方

`ChatCompletion` 使用 HTTPS Chat Completions 形状的接口：messages、model、
response_format=json_object、max_completion_tokens。返回须有一个 choices、finish_reason=stop
和字符串 message.content；拒绝 refusal、截断、未知字段及无效摘要 JSON。
依据：[官方接口参考](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)。
兼容服务必须支持这些字段，不假设所有宣称兼容的服务均可直接使用。
没有默认供应商地址或默认模型；应用初始化时显式调用 `build_from_env()`：

- `MEETTRACE_SUMMARY_ENDPOINT`：完整 HTTPS completion endpoint，不含 key/query。
- `MEETTRACE_SUMMARY_MODEL`：服务支持的模型名称，优先使用可固定的版本。
- `MEETTRACE_SUMMARY_API_KEY`：只在服务器环境设置，不入 Git、不放前端。

代码不自动读取 .env 文件；由部署环境或启动器注入。不要在日志或聊天中粘贴密钥。
版本标识由模型配置、提示词、结构、分块策略与预算计算，不包含密钥。
更换供应商或模型配置会改变 service.version；供应商可变模型别名仍可能改变实际行为。

默认每块最多 2 次尝试，每次输出上限 2,500 tokens；429、500、502、503、504 和网络传输错误有限重试。
400/401/403/重定向等错误不重试；错误信息不包含 key、响应正文或转写。
请求不跟随重定向，不把凭据转发到另一地址。响应最多 256,000 bytes。
最多 32*2=64 次 HTTP 尝试（还受整体 deadline 限制），不等同于实际费用预算。
重试超时请求可能重复计费；真实启用前须确认模型、预算与数据发送范围。

Context 提供协作式取消/deadline；HTTP 超时最多 15 秒且受剩余 deadline 限制。
阻塞网络读取不能被 stop 立即强杀，取消通常在读取返回或超时后的检查点生效。
可通过直接构造 ChatCompletion / GroundedSummaryService 调整尝试数、输出上限和块预算。

## A/B 接入

现有后端依赖已包含固定 httpx/httpcore/certifi；不增加第二套后端。
在已配置环境中构建服务，并替换 A 已有真实 Services 集合中的 summary 与版本：

```python
from dataclasses import replace
from meettrace_backend.summary import build_from_env

summary = build_from_env()
services = replace(
    real_services,
    summary=summary,
    versions=real_services.versions.model_copy(update={'summary': summary.version}),
)
# A 的真实 pipeline 使用 services。
# 现有重试入口：create_app(summary_services=services)
```

这里 `real_services` 是 A 已组装的真实六服务集合；不能将此版本混入 demo=True/mock 服务。
本模块不直接访问 SQLite 或覆盖旧结果；版本竞态和摘要失败后的转写保留继续由现有 pipeline 负责。

## 显式独立运行

设置上述环境变量后，以下命令会向选定服务发送转写并可能产生费用；本次未执行真实调用。
输入为公共 TranscriptResult JSON，最多 5 MiB，路径按当前目录解析。

```bash
python SystemCode/backend/run_summary.py --transcript Dataset/example-transcript.json --summary-revision 1
```

stdout 返回公共 SummaryResult；失败退出码 2；默认整体 timeout 120 秒。
该入口只生成结果，不写数据库；线上摘要 revision 必须由现有 pipeline 分配。

## 离线验证与待办

```bash
python -m pytest SystemCode/tests/test_summary_service.py -q
```

测试使用原创合成转写和 httpx.MockTransport，覆盖版本、来源/摘录、未知负责人、分块尾部、
重复/冲突、输入预算、取消、HTTP 重试、错误脱敏、截断响应和缺失配置。
尚未验证真实模型质量、供应商兼容性或完整 HTTP 生命周期。
供应商确定后，用授权样本进行小规模真实调用，再人工评估事实、遗漏、负责人/期限及引用支持度。
