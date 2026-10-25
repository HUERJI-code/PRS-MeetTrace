# C → A/B：VAD、摘要与用户流程集成指南

原 Pipeline 交接继续有效。A 另有未发布的本地 turn/segment 候选，CLI 禁用摘要；callable 显式注入才调用 C，粗时间 needs_review 会触发现有 owner-null 防线。 参见[处理路线、调用前提与验证边界](A_PROCESSING_ROUTES.md)。

更新：2026-10-25。本文给 A/B 说明如何接入 C 已完成的模块，以及各自的剩余工作。

## 1. 交付状态和代码获取

C 已完成：轻量 CNN VAD 独立推理服务、可配置的摘要服务、来源校验与长转写分块、用户指南和人工评估清单。**真实 HTTP 全流程尚未接通，摘要供应商尚未确定，不能将独立模块通过等同于完整系统通过。**

C 的独立模块已随 `8f83e22` 合入 main。以下为原交付分支依次继承的历史提交：

| 提交 | 内容 |
| --- | --- |
| `84d493d` | VAD 基线与真实候选模型推理 |
| `781ba63` | 可配置摘要、来源检查与离线测试 |
| `ab215dc` | 用户指南及评估清单 |

A/B 可同步包含 `8f83e22` 的 main 获取这些模块，无需重复合并历史分支或复制实现。此合入不包含 A 未发布的本地 turn/segment 代码，也不表示 HTTP 模型全流程已接通。

2026-10-25 更新：原 Tiny CNN 推理权重已获授权随 Git 提供，见 [权重说明](../SystemCode/models/vad/bundle/README.md)；实验数据、模型权重、密钥和运行结果继续留在 ignored Dataset。

## 2. 总体调用关系

```text
A：上传 → 解码为标准音频 → 现有 Pipeline
  C：VAD(Recording, Context) → SpeechIntervals
  A：ASR + alignment → Recognition / WordTimeline
  B：speaker(Recording, SpeechIntervals, Context) → SpeakerTimeline
  B：transcript 合并 → TranscriptResult
  C：summary(TranscriptResult, summary_revision, Context) → SummaryResult
A：现有编排持久化结果、版本与状态
B：现有网页查询、来源回听、摘要重试和导出
```

这是接口关系示意，实际阶段顺序与事务由已有 Pipeline 控制。所有模块共享一套后端和公共 DTO；C 服务不访问数据库，不增加独立 HTTP 服务。

## 3. A：接入 VAD

- 代码：`SystemCode/models/vad/meettrace_vad/runtime.py`。
- 工厂：`build_service(model_path)`；调用：`vad(recording, context)`。
- 输入：公共 Recording，指向已准备好的 **16 kHz、mono、PCM16 WAV**；不接收上传容器或人工标签。
- 输出：公共 SpeechIntervals，保持原录音秒时间轴；无语音为 `intervals=[]`。
- 版本：`vad-tinycnn-v2-e6-t0.15-zero-v1`，从 `vad.version` 读取并登记。

仓库已提供 `SystemCode/models/vad/bundle/runtime.npz`，可直接加载或复制到 `Dataset/checkpoints/vad/cnn-v2/runtime.npz`：

```text
SHA256: 20a3649c85e75b8a38c14fd041fe4c4e5c8b11c7aed209803040457b74c6e0a5
```

配置锁为 `SystemCode/models/vad/model.lock.json`。初始化时校验权重，缺失或校验失败就明确报错，不能自动换成 mock 或能量基线。运行只需已有 NumPy 及公共契约，不需要 PyTorch/CUDA；重新导出模型才需要额外 PyTorch。

把 `SystemCode/models/vad` 和 `SystemCode/backend` 加入 import path。在服务初始化时加载一次，模型路径使用应用配置得到的绝对路径，避免依赖启动目录。

## 4. A：接入摘要并注册版本

代码：`SystemCode/backend/meettrace_backend/summary/`。`build_from_env()` 构建摘要服务；没有默认供应商或模型。以下配置仅在服务端注入，代码不会自动加载 `.env`：

| 环境变量 | 内容 |
| --- | --- |
| `MEETTRACE_SUMMARY_ENDPOINT` | 完整 HTTPS completion endpoint，不含凭据或 query |
| `MEETTRACE_SUMMARY_MODEL` | 支持的模型名称，尽量固定版本 |
| `MEETTRACE_SUMMARY_API_KEY` | 服务端密钥，不入前端、日志或 Git |

供应商仍待确定；当前无需填写虚假配置或发起真实调用。选定后先确认其支持 messages、JSON object 输出与 max_completion_tokens 等适配字段，并用授权样本验证兼容性及费用。不能假设所有“兼容”服务都能直接使用。

以下为**集成示意，不是现成启动脚本**。`real_services` 须由 A 先构建为包含 A/B 真实适配器的 Services；`vad_model_path` 来自 A 的路径配置：

```python
from dataclasses import replace
from meettrace_vad.runtime import build_service
from meettrace_backend.summary import build_from_env

vad = build_service(vad_model_path)
summary = build_from_env()
services = replace(
    real_services,
    vad=vad,
    summary=summary,
    versions=real_services.versions.model_copy(update={
        'vad': vad.version,
        'summary': summary.version,
    }),
)
```

A 的真实 Pipeline 使用同一 `services`。已有摘要重试入口通过 `create_app(summary_services=services)` 接入，但这**只提供重试依赖，不会自动启动上传后的完整模型流程**。A 仍需完成任务领取、模型生命周期、失败恢复、退出清理与真实 readiness。不要将真实服务混入 `demo=True` 的模拟集合，也不要在尚未集成时把 `processing_ready` 改成 true。

摘要 revision 由现有编排分配，不能让模型自行生成。服务返回后继续走现有公共校验与事务发布；新转写使旧摘要过期，失败保留已完成转写，重试仅执行摘要。独立 `run_summary.py` 只输出 JSON，不写数据库，不能代替线上编排。

## 5. B：接收 VAD 与输出合并转写

B 的 speaker 服务接收 A 传递的预测 SpeechIntervals，不自行替换为人工语音区间或真实人数。区间使用原录音时间，不因裁剪或去静音重新从零计时；空语音遵循现有 Pipeline 的空结果路径。

合并 TranscriptResult 时保留以下约定，否则摘要与回听无法可靠对接：

- meeting_id、transcript_revision 和稳定 segment_id 与当前结果一致。
- 文本来自识别结果，不为了摘要润色或改写；词身份和覆盖遵循公共契约。
- 未知、重叠、不确定归属保留 needs_review；无可靠时间使用 null，不造时间。
- Speaker 标签仅在会议内有效，不自动推断真实姓名。

C 的摘要直接消费 B 的 TranscriptResult，无需 B 新增一套摘要输入格式。摘要 source_segment_ids 引用其中的 segment_id；回听时间由当前转写查询，不由摘要生成。

## 6. B：网页、重试和导出对接

既有页面/API 已实现主要行为，本次不要求改公共 schema。联调时重点核对：

| 场景 | 页面/API 应有行为 |
| --- | --- |
| 摘要完成 | 展示要点、决定、行动项；未知 owner/due_date 不补默认值 |
| 点击来源 | 从当前转写取时间；清除遮挡来源的筛选并定位；无时间只定位文字 |
| 摘要失败 | 转写仍可读、可回听、可导出；重试只请求摘要 |
| 服务未配置 | 显示明确不可用提示；不将 mock 内容冒充真实结果 |
| 转写更新 | 旧摘要过期，不展示错配来源；重生成绑定当前 revision |
| 导出 | 显式传当前版本；只附带当前已完成摘要；冲突提示重新加载 |

引用存在和摘录真实不保证语义正确。页面不要宣称摘要已完成事实核验；人工评估由 C 负责组织。前端依赖安装时报告 10 项漏洞（2 low、2 moderate、4 high、2 critical），请 B 核查影响并按自身分支流程修复和回归；该数字是当次审计结果，不代表已确认的可利用漏洞数。

## 7. 服务限制与需要共同观察的问题

- VAD 候选按 dev F1 选择，相比能量基线误检减少但召回降低。A/B 联调需检查短回复被漏检时对 ASR、说话人和行动项的影响；test 不用于调参。
- 摘要默认每块 12,000 UTF-8 bytes、最多 32 块，按完整片段分块。这不是 token 预算，供应商确定后需核对上下文窗口。
- 单片段/总块数超限在调用前失败，不丢弃尾部。任何块失败不发布部分摘要。
- 相同文本去重会合并来源；不同措辞的语义重复和跨块冲突可能保留，没有全局语义纠错保证。
- 引用含 needs_review 时 owner 清空；非空 owner/due_date 必须有原文证据，但仍需人工检查是否误解。
- 默认每块最多两次 HTTP 尝试；超时重试可能重复计费。整体截止时间与取消是协作式，不能立即终止正在运行的网络读取或 NumPy 调用。
- macOS 原音频工作进程不受支持。正式后端联调在项目支持的 Windows/Linux 环境进行；本地独立测试不替代完整验收。

## 8. 推荐联调顺序与验收

1. **C → A/B**：共享代码及校验过的 runtime.npz；A 验证可加载，B 确认区间接口。
2. **A+B+C**：在支持的平台用一个授权短音频运行真实 VAD→ASR/对齐→speaker→transcript，检查原时间轴、空语音、短回复和不确定标记。先验证转写链路，不伪造摘要成功。
3. **A+C**：供应商确定并配置后，以少量授权转写验证摘要兼容性、来源、版本、取消/失败与预算，再注册同一服务到完整流程及摘要重试。
4. **B+C**：按用户指南验证来源跳转、失败保留转写、过期摘要与导出版本；保存实际截图/记录。
5. **A 统筹**：验证正常上传能走完真实流程、重启/失败恢复和健康状态；C 依据固定样本完成人工评估。只有这些检查通过后再宣称完整流程可用。

从仓库根、安装相应测试依赖后执行离线回归：

```bash
python -m pytest SystemCode/tests/test_vad_service.py SystemCode/tests/test_vad_baseline.py SystemCode/tests/test_public_contracts.py SystemCode/tests/test_summary_service.py -q
```

前端在 `SystemCode/frontend` 执行 `npm ci`、`npm run lint`、`npm run test:ci`、`npm run build`。已有记录：VAD/公共契约 100 项、摘要 31 项、前端 84 项通过；不等于本次已重跑全部测试，不等于真实模型完整 E2E 通过。

联调问题请保留：代码提交、平台、meeting_id、结果版本、服务版本、阶段、request_id、预期/实际现象。不要在共享记录中放密钥或未经授权的会议正文。模型/服务缺陷交 C；生命周期/存储交 A；说话人/合并、页面/导出交 B。

## 9. 详细资料

- [VAD 服务交接与独立 CLI](../SystemCode/models/vad/HANDOFF.md)
- [摘要配置、预算与接入说明](../SystemCode/backend/meettrace_backend/summary/README.md)
- [公共编排协议与版本事务](../SystemCode/backend/meettrace_backend/pipeline/README.md)
- [用户安装与操作指南](../ProjectReport/INSTALLATION_AND_USER_GUIDE.md)
- [摘要人工评估和页面验收清单](C_EVALUATION_PLAN.md)
