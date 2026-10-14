# MeetTrace 接口契约草案

本文件为实施前的公共约定。字段明细见[分工表第 6 至 7 节](TEAM_WORK_ALLOCATION.md)。实际请求、错误码和验证 schema 随首批实现冻结。

| 对象或服务 | 提供者 | 使用者 |
| --- | --- | --- |
| AudioRecord、数据清单、标准音频 | A | B/C |
| SpeechIntervals、VADService | C | A 的编排、A 的 ASR、B 的说话人分析 |
| WordTimeline、ASRAlignmentService | A | B |
| SpeakerTimeline、DiarizationService | B | A 的编排和 B 的合并 |
| TranscriptResult、TranscriptMergeService | B | A 保存，C 显示和摘要 |
| SummaryResult、SummaryService、ExportService | C | A 的公共存储，前端 |
| ProcessingStatus、上传/查询/音频访问 | A | 前端 |

ID 为字符串，JSON 字段为 snake_case。时间相对原录音开头、单位为秒，区间 `[start_sec, end_sec)`。对齐失败时间可空；说话人未知可空；无语音是空区间，不生成虚构转写。

转写递增版本，片段 ID 在同一版本内稳定；摘要与导出绑定对应版本。引用必须属于该版本，回听时间查询转写获得。摘要失败不丢转写，重试只运行摘要阶段。

API 统一 `/api/v1`，拟支持会议上传、列表、状态、原录音、转写、摘要、摘要重试和导出。错误至少包含 `code`、`message`、可选 `details`；具体状态码和响应 schema 由 A 统筹冻结。

首批 API 可生成 OpenAPI 后，再按需要加入脱敏 Postman collection 和本地环境模板。当前没有在线业务服务或伪造的 API 验收结果。
