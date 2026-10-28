# A 处理路线与运行交接

更新：2026-10-28。本文是使用与集成说明，不是实验报告或最终报告。

当前补充：冻结整段 ASR/全局 CTC 路线已可通过 `SystemCode/backend/run.py --model-services` 显式接入本地HTTP，使用真实TCN VAD和B speaker/词级合并；普通启动仍只准备音频，摘要未配置。本机真实GPU有限功能验收已覆盖完整ES2011a（1113.845375秒）、60秒语音、2秒静音、导出/Range、运行中及排队取消、ASR checkpoint保存后停服/重启恢复。完整会议的识别words和对齐words与冻结整段对照完全一致，恢复只发布revision1，结束后无活跃queue/worker或lease；详细receipt仅保留本地。真实摘要已另行完成多短样本功能验证；这些不构成质量 benchmark、完整会议摘要质量或跨平台验收。A本地turn/segment候选的代码、路线与验证边界未变；下文2026-10-25候选记录保留为历史。

## 当前默认与本地候选

| 路线 | 入口与行为 | 输出/边界 |
| --- | --- | --- |
| 已发布默认/对照 | `SystemCode/models/inference/run.py`：整段音频按 30 秒外窗 ASR，再做 Robust-Libri 全局 CTC | Recognition、WordTimeline 和诊断；CLI 不自动调用 B/C、数据库或摘要 |
| 显式 HTTP 模型 Pipeline | `SystemCode/backend/run.py --model-services`：`vad → asr → alignment → speaker → transcript` | B 用 WordTimeline 做词级归属与合并；持久队列/可终止worker；未配置摘要时保留转写并报告partial_success |
| A 本地 turn/segment 候选 | `SystemCode/backend/run_turns.py`：预测语音/说话人驱动裁片，A 直接构建既有 TranscriptResult | 仅写 ignored Dataset；不生成 WordTimeline、不调用 B word merge、不写 DB/current_results |
| 普通 HTTP | 上传后真实解码/标准化 | 仍停 `queued/vad`，`processing_ready=false` |

**候选代码仅在 A 现有本地实现工作区/本地分支 `codex/a-turn-segment-adapter` 中存在，没有远程实现分支。**本地候选 Python 实现及专属测试不在本次发布范围。普通 GitHub 克隆不包含 `run_turns.py`、`turns` 的 Python 实现或 `test_a_turn_adapter.py`，无法直接运行候选命令。[turns README](../SystemCode/backend/meettrace_backend/turns/README.md) 是本地实现交接，不表示运行代码已发布。

两条 A 路线使用同一 Whisper medium full/update 252、冻结 v5 有限解码控制，权重 SHA256 为 `e0596a7b6a1f4271eb4faf40032faf31e5e80407a3ed39a1986096176352b6e4`。当前整段 CLI/HTTP 默认使用 `Dataset/bundles/medium-hf-v1`，固定公开来源及自动获取规则见[推理说明](../SystemCode/models/inference/README.md)；旧包保留用于对应历史版本，不能绕过源兼容检查。下文候选命令的旧v2包对应其原本地实现/执行源，不代表候选被本次HTTP接线或重新验收。候选未切换默认模型或修改 B/C 接口，旧 small 资料保持历史身份。默认环境与包说明见[推理 README](../SystemCode/models/inference/README.md)。

## 调用与资产前提

先准备冻结推理环境、与执行源匹配的medium部署包和合规 **16 kHz mono PCM16 WAV**；独立 CLI 不替代上传音频准备。选定 medium/Robust 权重与完整 bundle 均不随 Git 获取。A 可单独共享已验证 bundle，接收方仍须 validate/preflight；`export` 只在具备 A 本地选定权重及其训练/选择 provenance 文件时可用，不能在普通克隆上凭空生成模型包。当前整段默认入口在具有相应本地资产的工作区运行，HTTP另需B/C选定资产及依赖，详见[后端说明](../SystemCode/backend/README.md)：

```powershell
.venv/Scripts/python.exe -B SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe -B SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-hf-v1 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001-control
.venv/Scripts/python.exe -B SystemCode/backend/run.py --model-services
```

**以下仅限 A 已有本地实现工作区（本地分支 `codex/a-turn-segment-adapter`，无远程实现分支）的仓库根目录：**

```powershell
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py preflight --bundle Dataset/bundles/medium-default-v2
.venv/Scripts/python.exe -B SystemCode/backend/run_turns.py infer --bundle Dataset/bundles/medium-default-v2 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --revision 1 --output Dataset/runs/turns/user-meeting-001-r1
```

候选 CPU preflight 先校验 C 选定 NPZ、B 五份预训练文件和微调权重，再校验同一 medium v2 包。本次 A 本机验收环境的预检在 CUDA 前明确列出七份缺失资产：C `Dataset/checkpoints/vad/cnn-v2/runtime.npz`、B 五份预训练文件与 `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`。需从负责人获取并按各自 lock 校验；不自动下载，不以 mock 或参考 VAD 兜底。CPU preflight 不证明 GPU 成功。

真实 infer 顺序为 CPU VAD → GPU B speaker → 释放 B 嵌入器 → 单次 Whisper runtime 处理全部 clips，GPU 阶段持共享 lease；默认不调用 Robust。相对路径锚仓库根，输出必须在 ignored Dataset 的新目录。默认 deadline 1800 秒，取消/失败清理拥有的资源；加载、hash、CUDA kernel 仅协作式检查，不能硬中断。

## 时间、文本与现有界面

规划在原始音频样本域完成。初版零 padding；明确相同 speaker 只跨不超过 0.2 秒的安全静音合并；每 clip 不超过 30 秒。保留短回复、未知归属和冲突重叠，不恢复独立的干净重叠音轨。

文字原样取 v5 选中结果，不做去重、词时间插值，也不拿 primary 时间拼接 fallback 文字。版本前缀为 `a-turn-coarse-v1-`：`aligned` 只表示 turn/crop 粗定位，不是语法句子精确边界或词级声学 CTC 成功。每个粗片段均 `needs_review=true`；evidence 记录 `timing_source`、`granularity`、core/crop 样本和模型/策略来源。unresolved 保留原文且公开起止时间均 null；空 ASR 只留 sidecar 条目，因为公共 Segment 不接受空文字。

公共 schema 1.0.0 和 TranscriptResult 形状不变，但本地文件不会自动写 DB 或显示在网页。现有 UI 可能把粗时间复核显示为通用 “Check speaker”，旧阶段列表也未改线；复核原因不限于 speaker。

## 摘要、恢复和剩余集成

候选 CLI 禁用摘要。通用 `TurnAdapter` 只有显式注入 C 服务、声明服务 `version` 和 `provenance['summary']` 身份才运行摘要；`RealAdapter` 从服务的 `turn_provenance` 读取该身份。两者另行校验 `summary_revision`。C 既有 needs_review 防线会将引用这些粗片段的行动项 owner 清空；未进行收费摘要质量测量。

checkpoint 绑定执行源、音频、模型、预测和策略，仅允许 `--resume` 恢复自身未完成的同一 run；成功不可覆盖/恢复。输入、策略或模型变化需要新 run 和转写 revision。最终 `run-summary.json` 才证明成功；本地恢复不替代原 Pipeline 的数据库恢复，锁/失败细节见 [turns README](../SystemCode/backend/meettrace_backend/turns/README.md)。

B speaker/词级合并、C VAD/摘要独立模块已交付，C 交付随 `8f83e22` 合入 main。整段路线现已完成本地HTTP装配及上述有限功能验收；候选的HTTP接入、粗时间UI语义和LLM仍不在此次交付范围。两条独立CLI自身不包含Web生命周期。

## 验证范围与未测事项

下列为2026-10-25候选交接时已有本地QA，未因本次整段HTTP验收而扩充；它不覆盖未发布候选的真实B/C全链：

- 本地整套回归 763 passed、2 个平台 skip，已含最初 12 个 A 用例；补充后 A 专项 14 passed。两者重叠，不能相加声称 765 项整套回归。
- 独立 400 个合成区间案例检查 3,246,080 个语音样本的覆盖与归属；不证明真实模型预测正确。
- 两个固定真实音频 30 秒 GPU decoder-only 案例与封存 primary/trace/control 完全一致，并验证单次加载/关闭和 lease 清理；没有运行真实 VAD/B 全链，不能证明 WER 改善。

候选历史证据保留 ignored `Dataset/local-research/a-turn-segment-v1`；不发布原始结果、截图、研究脚本或大表。当时环境缺上述七份B/C资产，候选的真实B/C链、新WER/DER、时间质量及收费摘要均未测。该历史文档PR的CI不覆盖未发布候选。本次整段HTTP有限功能验收的本地receipt与这些候选记录分开保存，不把它算作候选通过。
