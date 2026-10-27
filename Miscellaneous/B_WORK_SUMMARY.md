# B 工作总结与后续计划

本文 B 的交付与历史指标保持原口径。A 未发布的本地候选复用 B speaker，由 A 直接构建粗转写并绕过 B 词级 merge；真实 B/C 全链尚未实测。 参见[处理路线、调用前提与验证边界](A_PROCESSING_ROUTES.md)。

更新日期：2026-10-27。B 负责 ECAPA-TDNN 说话人模型、聚类与人数估计、词级说话人归属与最终转写合并；2026-10-21 起同时负责原属 C 的 React 前端，并实现了摘要重试与导出接口；2026-10-27 起负责用户指南（分工调整见[分工表](TEAM_WORK_ALLOCATION.md)）。

本文记录交付内容、代码位置和接口状态。选择结果见[说话人模型说明](../SystemCode/models/speaker/README.md)；样本、训练、评估脚本与逐轮记录按项目规则只保留在本地 `SystemCode/experiments/` 与 `Dataset/local-research/speaker/`。除 B6 外，数字均为 dev（ES2011a–d）组件实验：语音输入为参考 VAD 并集，词时间为 AMI 参考对齐。B6 在冻结配置后对 test（ES2004a–d）评估了一次。

## 1 已完成

### 说话人模型与转写（B1–B5）

| 编号 | 内容 | 结果与位置 |
| --- | --- | --- |
| B1 | 说话人训练样本 | 从共享划分 train（ES2002/ES2005，8 名物理说话人）与 dev 生成单人非重叠片段，继承会议划分；脚本与样本留本地 |
| B2 | ECAPA-TDNN 微调 | SpeechBrain `spkrec-ecapa-voxceleb` 固定 commit 与 SHA256；AAM-softmax、质心初始化分类头、冻结前 2 个 block 和 BatchNorm 统计、说话人均衡采样。选定 v6 epoch 16，dev EER 19.84% → 18.11%。早期 v1–v3 因冻结参数与 BatchNorm 统计被改写而无效，已记录并弃用 |
| B3 | 滑窗与嵌入 | 1.5 s 窗口、0.75 s 步长，只在语音区间内切，时间保持原录音秒；`diarization/` 与 `models/speaker/meettrace_speaker/embedder.py` |
| B4 | 聚类与人数 | 余弦平均链接 AHC，阈值 0.80；少于 min(150 s, 窗口语音 10%) 的簇并入最近簇。DER（collar 0.25 s，含重叠）预训练 18.67% → 微调 16.98%，混淆 7.14% → 5.45%，人数 4 场对 3 场。参数冻结在 `model.lock.json`，版本 `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5` |
| B4b | 接入 C 的预测 VAD | 换成 C 的 Tiny CNN VAD 后 dev DER 34.02%；丢弃短于 0.5 s 的 VAD 片段后 30.99%，需复核片段 71% → 21%，人数 4 场全对。停顿连接会增加误检与混淆，不采用。见 speaker README |
| B4c | VAD 候选复测 | 说话人配置不变，C 的 TCN + 丢弃 <0.5 s 使 dev DER 30.99% → 23.43%，Tiny CNN 加中值无收益；词级归属 84.3–85.1%，对 VAD 不敏感。2.0 s 窗口可再降 DER 0.3–1.1 pp，但词级准确率与复核覆盖下降且人数不稳，未采用。2026-10-27 起默认改用 TCN 服务 |
| B5 | 词级归属与合并 | `transcript/` 的 `TranscriptMergeService`：词按最大时间重叠归属；对齐失败词不伪造时间；稳定片段 ID `seg-r{revision}-{序号}`；未知、不确定、重叠与失败均 `needs_review`。词级归属准确率 83–86% |
| B5b | 复核标记改进 | 误差分析发现离说话人切换点 0.25 s 内的词占 15%，却占 47% 的归属错误。新增切换点复核规则（`merge-change-v2`），被标出的错误从 37% 提高到 59%，标记中 44% 为真实错误，归属结果本身不变 |
| B6 | 最终组件评估（test） | 配置冻结后在 ES2004a–d 上只评一次。TCN 预测 VAD + 微调：DER 17.32%（预训练 18.56%），collar 0 跳过重叠 14.27%，人数 4 场全对，词级归属 87.19%（AMI 参考词时间）。参考 VAD 下微调 12.88%、预训练 12.78%，基本持平。微调的优势主要来自 ES2004a 一场，不能视为稳定提升。见 speaker README |

真实 `build_service` 在 GPU 上处理一场 dev 会议约 2 s。CI 测试使用合成音频与假嵌入器，不需要模型或 AMI。

### 前端与用户指南（原 C3、C4、C6 界面、C8）

`SystemCode/frontend/`：Vite 6、React 18、TypeScript strict、Vitest；全站一套设计 token 与共享组件，见[前端说明](../SystemCode/frontend/README.md)。

| 编号 | 内容 |
| --- | --- |
| B8 | 工程骨架与契约类型生成（`npm run contracts`，CI 检查漂移）；上传（拖放、格式与 200 MiB 预检、实测上传进度）、会议列表、处理阶段与退避轮询、健康状态提示 |
| B9 | 转写与回听：说话人颜色与筛选、点击片段播放、播放高亮与跟随、说话人着色的时间轴、复核/重叠/无时间标记与 "Needs review" 筛选。2026-10-27 起同一说话人的连续片段按话轮显示，只涉及部分片段的标记改为行内虚下划线（ES2011a：486 行 → 200 个话轮），窄屏增加导出跳转 |
| B10 | 摘要：要点/决议/行动项，来源按钮跳转并播放引用片段；失败或过期时重试；模拟结果标注 "Mock" |
| B11 | 导出：Text/JSON、仅在摘要为当前完成版本时可附带摘要，同源下载 |
| B13 | 用户指南：重写 `ProjectReport/INSTALLATION_AND_USER_GUIDE.md`，配 8 张界面截图（`ProjectReport/images/user-guide/`），覆盖上传、状态、话轮转写与回听、复核标记、筛选、摘要来源与重试、导出和手机布局；截图中的词来自 AMI 参考文本，已在指南中注明 |

### 后端接口（在 A 的公共入口上实现）

| 编号 | 接口 | 说明 |
| --- | --- | --- |
| B12 | `POST /meetings/{id}/summary/retry` | 请求内同步认领 summary-only 任务，后台线程运行，冲突即时 409；`Pipeline.retry_summary` 拆为 `claim_summary`/`finish_summary`。普通服务没有摘要服务时 409 `result_not_ready`，`run.py --demo-services` 仅对独立 demo 存储接入模拟摘要。C 的 SummaryService 通过 `create_app(summary_services=...)` 接入 |
| B11 | `GET /meetings/{id}/export`、`GET /meetings/{id}/exports/{export_id}` | `exports/` 转换器：export ID 由格式与版本组成，从只增不改的结果历史渲染 `ExportDocument` 或 UTF-8 文本，链接不可变，不存储导出文件，无数据库迁移 |

## 2 未完成与对接事项

- **VAD 已切换为 TCN（2026-10-27）**：C 在 main e36b866 把 TCN 封装为冻结的 `VadService`（`meettrace_vad.tcn_runtime.build_service`，epoch 6、阈值 0.075、服务内丢弃 <0.5 s，版本 `vad-tcn-e6-88f1e1f91e5f-pp-18a250677939`）。B 改用它作为说话人服务的预测 VAD 输入，dev 复测 DER 23.43%（Tiny CNN 30.99%）、词级归属 84.44%，与候选导出逐场一致；说话人配置与版本不变。剩余对接：A 在 HTTP 装配 `Services` 时使用该服务并登记 `versions.vad = vad.version`（需要 PyTorch，见 VAD HANDOFF）。VAD 与说话人配置均已冻结。
- **B6 说话人评估**：组件层面已完成（见上表，2026-10-27）。带真实 ASR/对齐的端到端评估由 A 在最后整合 B/C 模型时完成；B 的配置不再调整。
- **HTTP 模型生命周期**：说话人与合并服务已实现编排协议，等待 A 把真实 Services 接入 HTTP 处理流程。
- **对接 C**：SummaryService 接入摘要重试；前端已按契约显示摘要与来源，无需修改。
- **用户指南**：B 维护。整合后用真实 ASR/摘要结果替换走查截图；`npm audit` 中 react-router 的 3 项运行时 high 漏洞待评估升级。

## 3 后续模型优化

按收益与工作量排序。全部只在 dev 上选择，test 仅用于冻结后的最终评估。

| 顺序 | 方向 | 预期收益 | 代价与依赖 |
| --- | --- | --- | --- |
| 1 | 端到端重测与复核规则校准 | 预测 VAD 下切换点与区间都会变化，需确认复核规则与阈值仍成立；必要时在 dev 上重选 `change_review_sec` 与聚类阈值 | 依赖 A/C 接入；不训练 |
| 2 | VAD 误差的下游处理 | 2026-10-27 已在 dev 上用 TCN 评估：DER 23.43% 中重叠漏检 11.5 pp、VAD 漏检 3.9 pp、误检 3.8 pp、混淆 4.1 pp。丢弃短区间会损失更多正确语音；把源 VAD 区间短于 1–2 s 的片段标为复核，新增标记多落在正确词上，收益在噪声内。未采用，配置不变 | 完成；整合后如真实 ASR 在短区间幻听，再用端到端数据复核 |
| 3 | 重叠语音检测 | 约 11.5% 的 DER 与约 84% 的词级归属错误位于重叠语音，单标签系统无法覆盖；加入预训练重叠检测模型后可为重叠段分配第二说话人或至少准确标记 | 大；新依赖与资源预算 |
| 4 | 嵌入与聚类改进 | 窗口长度/步长、PLDA 或谱聚类替代 AHC、按会议的嵌入归一化；主要降低约 5.5% 的混淆 | 中；只改推理与聚类 |
| 5 | 扩大训练数据与增强 | 训练集仅 8 名说话人，微调主要适应远场声学；加入更多 AMI 系列（与 dev/test 参与者不重合）或 MUSAN/混响增强 | 大；需 A 调整共享数据清单并核查参与者，影响 A、C 的实验 |

dev 与 test 各只有 4 场会议、4 名说话人，零点几个百分点的差异统计上不稳定；报告中应如实标注组件实验与端到端结果的区别。
