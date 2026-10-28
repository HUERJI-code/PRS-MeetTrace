# MeetTrace 项目范围

2026-10-28 当前交付状态：显式 `--model-services` 已接入真实 TCN VAD、冻结 medium/v5 整段 ASR/全局 CTC 与 B speaker/词级合并；独立 `--summary-services` 已接入真实摘要和重试。OpenAI `gpt-6-luna` / reasoning `none` 已通过多个短样本功能验证。普通启动仍仅准备音频并停 queued/vad。完整会议摘要语义、广泛定量质量评价和跨环境交接仍待验收；本地 turn/segment 候选不在本次发布范围。

以下带旧日期或分步编号的未接入/未完成描述记录当时边界；当前行为以本段、[后端说明](../SystemCode/backend/README.md)和[推理说明](../SystemCode/models/inference/README.md)为准。

摘要集成补充：独立 `--summary-services` 接入 C 的真实来源校验服务、摘要 worker 与 full/retry 调用 gate，默认关闭；支持已有转写的 HTTP 摘要-only 模式。配置 ready 仅为本地条件，无启动网络探针。用户选定 OpenAI `gpt-6-luna`/reasoning `none` 用于首轮短样本验证，已完成有限真实请求验证；这不代表完整会议摘要质量通过。密钥仅存在服务器环境，预算与边界见[摘要说明](../SystemCode/backend/meettrace_backend/summary/README.md)。

2026-10-28 当前状态：显式 HTTP 模型模式已接入冻结 medium/v5 整段 ASR + 全局 CTC、真实 TCN VAD 和 B speaker/词级合并，并提供持久排队、进程超时/取消及恢复。普通启动仍停 queued/vad。摘要未配置时转写可查询/导出，状态为 partial_success；health 1.2.0 将转写与摘要就绪分别报告。本机真实GPU/HTTP有限功能验收已覆盖一场完整会议、短语音、静音及取消/重启恢复；模型质量benchmark、完整会议摘要与跨平台验收仍待完成。A turn/segment 是未发布的本地候选，本次不启用。参见[后端说明](../SystemCode/backend/README.md)和[处理路线边界](A_PROCESSING_ROUTES.md)。下文旧日期的待集成状态保留为历史。


**2026-10-25 当前默认决定：**后续项目 ASR 使用微调后的 Whisper medium full/update 252，采用已冻结 v5 有限解码控制；独立公开入口与默认相对路径见 inference README。旧 small 配置、基线、模型包和历史结果保持冻结，仅用于明确的历史复现。B/C integration、HTTP 模型生命周期和 processing_ready=false 状态不变。

## 核心流程

上传英文会议录音，识别语音区间、转写文字和说话人，合并带时间戳的转写，生成包含证据链接的摘要、决定和行动项。用户可筛选 Speaker、回听原录音并导出结果。

| 模块 | 负责人 | 目标 |
| --- | --- | --- |
| Whisper medium | A | 微调并比较 WER |
| ECAPA-TDNN | B | 微调、聚类并评估 DER 和人数 |
| 轻量 VAD | C | 训练并与能量基线比较 Precision/Recall/F1 |
| 公共后端与对齐 | A | 一套 FastAPI、SQLite、原录音时间和版本管理 |
| 最终转写合并 | B | 词时间与说话人区间匹配，保留不确定标记 |
| 网页与导出 | B | React 网页、回听、筛选、来源跳转、导出与摘要重试接口（2026-10-21 由 C 转来） |
| 摘要 | C | 外部 LLM API、服务端来源检查、长录音分块 |

## 范围边界

首版处理上传录音，使用录音内匿名 Speaker 标签。实时会议接入、跨会议身份识别、真实姓名识别和重叠语音独立音轨恢复属于后续扩展。数据采用AMI Scenario-only开发子集，train ES2002/ES2005、dev ES2011、test ES2004各a/b/c/d；统一Array1-01单远场通道，见[数据说明](../SystemCode/data/README.md)。

摘要必须引用当前转写的片段；未知负责人或期限保留为空。模型、VAD 阈值和聚类设置由验证集选择，测试集用于最终评估。

## 早期阶段记录（历史，当前状态见页首）

公共配置/DTO、单一 FastAPI、SQLite/文件/版本存储、HTTP 上传查询、真实音频准备、16 场 AMI 共享数据及内部六阶段编排已实现。Whisper ASR、CTC 词级对齐与独立模型包/推理入口可用于交接；B/C 独立模块已交付，真实服务装配、HTTP 模型生命周期及完整用户流程仍待 integration。见[实施计划](IMPLEMENTATION_PLAN.md)和[独立推理说明](../SystemCode/models/inference/README.md)。

## 已冻结选项与早期集成安排（历史，当前状态见页首）

上传WAV/FLAC/MP3/M4A、1–2通道、8–96kHz、3600秒/200MiB，内部16kHz mono及原录音秒时间轴已作为工程默认冻结；实际解码支持按音频步骤实现。API与结果schema版本为1.0.0，详见[公共契约](API_CONTRACT.md)。AMI子集及房间麦克风已冻结；第9步独立对齐固定预训练Wav2Vec2/CTC，公共配置形状保持；C 的 VAD 网络/特征及选定阈值、B 的选定嵌入模型及聚类阈值已由各自独立候选与 model.lock.json 冻结。剩余工作为真实预测输入下的联合校准/验收、摘要供应商与型号选择、HTTP 端到端集成；不得据此沿用参考输入组件指标声称完整系统通过。共享配置中的 null 不覆盖各模块已冻结的 lock，也不表示这些选定候选尚未实现。


## 仓库交付边界

GitHub 保存项目运行/集成代码、必要测试、CI、配置与运行交接说明。准确度改进的独立实验代码、逐轮文档和结果只保留本地；不以逐轮实验报告作为仓库交付物。当前不写最终报告，integration 后再汇总模型调整全过程。数据与权重继续位于 ignored Dataset，test 不用于调参。
