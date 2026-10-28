# ECAPA-TDNN 说话人模型

B 原 speaker 与 WordTimeline 合并接口保持不变；A 未发布的本地候选复用 speaker，由 A 自行构建粗 turn 转写，不调用 B 词级 merge，真实全链尚未实测。 参见[处理路线、调用前提与验证边界](../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

负责人：B。在 C 的预测语音区间内滑窗提取 ECAPA 嵌入，用余弦平均链接层次聚类（AHC）估计人数并生成匿名 `SpeakerTimeline`，再交给转写合并。系统自行估计人数，推理时不输入真实人数、AMI reference 或耳麦通道。

## 代码位置

| 位置 | 内容 |
| --- | --- |
| `SystemCode/backend/meettrace_backend/diarization/` | 滑窗、AHC、最小说话人合并、复核标记与 `SpeakerDiarizationService`（实现编排的 `SpeakerService`）；只依赖 numpy/scipy |
| `SystemCode/models/speaker/meettrace_speaker/embedder.py` | 哈希校验的离线 ECAPA 嵌入器与 `build_service()`；torch/SpeechBrain 延迟导入 |
| `SystemCode/models/speaker/model.lock.json` | 预训练快照 commit/哈希、选定微调权重哈希、冻结聚类参数与服务版本 |
| `SystemCode/backend/meettrace_backend/transcript/` | 词级说话人归属与分段的 `TranscriptMergeService`（实现 `TranscriptService`） |
| `SystemCode/tests/test_diarization.py`、`test_transcript_merge.py` | CI 离线测试：合成音调/频谱假嵌入器与合成词/说话人时间轴，按编排合并规则校验，不需要模型或 AMI |

B 的整体进度、对接事项与后续优化见 [B 工作总结](../../../Miscellaneous/B_WORK_SUMMARY.md)。样本准备、微调训练、DER 评估脚本和逐轮记录按项目规则保留本地（`SystemCode/experiments/`、`Dataset/local-research/speaker/`），最终课程提交包另行收录。

## 模型与获取

- 预训练：[speechbrain/spkrec-ecapa-voxceleb](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb)，Apache-2.0，固定 commit `0f99f2d0ebe89ac095bcc5903c4dd8f72b367286`，5 个文件放在 `Dataset/checkpoints/speaker/pretrained/`，加载前逐个核对 lock 中的 SHA256。`hyperparams.yaml` 内的 Hub 路径被覆盖为本地目录，运行时不联网。
- 微调：在共享划分 train（ES2002/ES2005，8 名物理说话人）的单人非重叠片段上，以 AAM-softmax 微调 embedding model（冻结前 2 个 block 与 BatchNorm 统计，说话人均衡采样）。选定权重 `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`（83 MB），SHA256 `b620444c…bb10`，完整值见 lock。权重不进 Git 历史，发布为本仓库的 GitHub Release 附件；哈希不符即拒绝加载。

获取权重（从仓库根运行，需要本仓库的访问权限）：

1. 微调权重：打开仓库 Releases 中的 `speaker-ecapa-ft-v6e16`，下载 `ecapa-ft-v6-epoch-16.safetensors`，保存为 `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`。已登录 GitHub CLI 时也可：

   ```bash
   gh release download speaker-ecapa-ft-v6e16 -p 'ecapa-ft-v6-epoch-16.safetensors' -O Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors
   ```

2. 预训练快照（固定 commit，`huggingface-hub` 已在推理依赖中）：

   ```bash
   python -c "from huggingface_hub import hf_hub_download as d; [d('speechbrain/spkrec-ecapa-voxceleb', f, revision='0f99f2d0ebe89ac095bcc5903c4dd8f72b367286', local_dir='Dataset/checkpoints/speaker/pretrained') for f in ('hyperparams.yaml', 'embedding_model.ckpt', 'mean_var_norm_emb.ckpt', 'classifier.ckpt', 'label_encoder.txt')]"
   ```

3. 校验：`build_service` 加载时会逐个核对 lock 中的 SHA256，不符即报错；也可先手动执行 `sha256sum Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`（Windows：`Get-FileHash`）。

安装（Python 3.11+，CUDA；CI 不安装）：

```bash
python -m pip install -r SystemCode/backend/requirements.txt
python -m pip install -r SystemCode/models/inference/requirements-cuda.txt
python -m pip install torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r SystemCode/models/speaker/requirements-runtime.txt
```

## 推理与装配

```python
from meettrace_speaker.embedder import build_service
from meettrace_vad.tcn_runtime import build_service as build_vad

vad = build_vad()                                      # C 的 TCN VadService，内部丢弃 <0.5 s
speaker = build_service(REPOSITORY, device='cuda:0')   # SpeakerDiarizationService
speaker(recording, vad(recording, context), context)
# Services(versions=Versions(..., vad=vad.version, speaker=speaker.version, ...), vad=vad, speaker=speaker, ...)
```

说话人服务的预测 VAD 输入使用 C 的 TCN 服务（`vad-tcn-e6-88f1e1f91e5f-pp-18a250677939`，安装见 [VAD 交接](../vad/HANDOFF.md#tcn-正式服务封装2026-10-27)）。dev 上经该服务复测 DER 23.43%、词级归属 84.44%，与候选导出逐场一致。本服务的 0.5 s 过滤与 TCN 服务内部过滤相同，重复应用不改变结果；Tiny CNN 仍可输入，但 dev DER 为 30.99%。

需要把 `SystemCode/backend`、`SystemCode/data`、`SystemCode/models/speaker` 加入 import path（pytest 已配置）。服务输入只有 `Recording` 与预测 `SpeechIntervals`，输出原录音秒时间轴上的 `SpeakerTimeline`，版本 `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5`，不得以 `mock-` 开头。循环内调用 `context.check()` 支持协作式取消。

处理规则：

- 输入区间先丢弃短于 0.5 s（`min_speech_sec`）的片段：C 的帧级 VAD 不做平滑，短碎片多为误检。停顿连接 `bridge_gap_sec` 保留为 0（理由见下文）。
- 窗口 1.5 s、步长 0.75 s，仅在语音区间内切；末窗右对齐覆盖尾部。短于 0.5 s 的区间不单独嵌入。
- AHC 余弦距离阈值 0.80；拥有语音少于 min(150 s, 窗口语音总长 10%) 的簇并入最近簇，人数即剩余簇数。10% 上限防止短录音中的真实说话人被 150 s 绝对下限合并。
- 每个窗口归最近质心；最近与次近质心相似度差 < 0.05 标 `uncertain`。无窗口短区间在 1 s 内继承相邻说话人并标 `uncertain`，否则 `speaker_id=null`。两者都 `needs_review=true`。
- 标签按首次出现编号为 `Speaker 1`…，只在本录音内有效。单通道聚类不检测重叠说话，`overlap` 恒为 false；无语音返回空列表。

## 转写合并（TranscriptService）

`SystemCode/backend/meettrace_backend/transcript/` 的 `TranscriptMergeService` 实现编排的 `TranscriptService`，把 A 的 `WordTimeline` 与本模块的 `SpeakerTimeline` 合成 `TranscriptResult`，版本 `merge-change-v2`。只依赖公共 DTO，不需要模型：

```python
from meettrace_backend.transcript import TranscriptMergeService

transcript = TranscriptMergeService()
# Services(versions=Versions(..., transcript=transcript.version, ...), transcript=transcript, ...)
```

- aligned 词归属到与其时间重叠最多的说话人区间；另一说话人覆盖该词 ≥30% 标 `overlap`；所属区间需复核则词 `uncertain`；不在任何区间内的词在 0.5 s 内继承最近说话人并标 `uncertain`，否则 `speaker_id=null`。
- 说话人切换点取相邻两个不同说话人区间之间的中点（同一说话人区间的分割、`speaker_id=null` 区间都不算切换）；词距离切换点 ≤0.25 s（`change_review_sec`）即标 `uncertain`。dev 上这类词占 15%，却占归属错误的 47%。
- failed 词保留文字和顺序、时间双 null；前后 aligned 词说话人一致时继承并标 `uncertain`，否则未知。failed 词单独成段，相邻片段仍保留可回听时间。
- 说话人变化、复核状态变化、aligned/failed 切换、停顿 >1 s、片段超过 30 s 或 60 词时分段；不拆分单词、不改写文字，aligned 片段首尾时间取自首尾词。
- `segment_id` 为 `seg-r{revision}-{序号}`，同一转写版本内稳定；`speakers` 原样沿用 `SpeakerTimeline`。未知、不确定、重叠或 failed 片段均 `needs_review=true`。

## 选择结果（dev，组件实验）

参数只在 dev（ES2011a–d，每场 4 人）选择，test 未使用。语音输入为参考 VAD 并集，C 的预测 VAD 接入后须重新做端到端评估。DER 为 10 ms 帧、一对一最优映射。

| 编码器 | 阈值 | DER（collar 0.25 s，含重叠） | DER（collar 0，跳过重叠） | 估计人数 |
| --- | --- | --- | --- | --- |
| 预训练 | 0.82 | 18.67% | 10.19% | 4, 4, 4, 4 |
| 微调 v6 epoch 16（选定） | 0.80 | 16.98% | 8.12% | 3, 4, 4, 4 |

两者均使用 min(150 s, 10%)。约 11.5% 为重叠语音的第二说话人漏检，单标签系统无法覆盖；微调把混淆从 7.14% 降到 5.45%。

## 局限

- 训练集只有 8 名说话人，微调主要适应 AMI 远场声学；dev/test 各 4 人，零点几个百分点的差异统计上不稳。
- 150 s 下限按 18–33 分钟会议调出；发言很少的参与者可能被合并（ES2011a 少估 1 人）。
- 预测 VAD 的误检/漏检会直接传给本模块：接入 C 的 Tiny CNN VAD 后 DER 约为参考 VAD 的 1.8 倍，换 TCN 候选后约 1.4 倍，见下文。
- 词级归属组件检查（dev，AMI 参考词时间 + 参考 VAD）准确率约 83–86%。`merge-change-v2` 标记约 17–23% 的词为需复核，覆盖 53–70% 的归属错误（v1 为 9–14% / 31–49%），其余错误主要是重叠语音中被单标签系统归给主说话人的词；复核状态变化会切分片段，片段数约增加 1/4。实际 ASR/CTC 词时间与预测 VAD 已用于真实 HTTP 有限功能验收；该输入下的广泛词级归属定量评价仍待完成。

## 复核标记选择（dev，组件实验）

输入同上（AMI 参考词时间 + 参考 VAD 并集 + 选定说话人服务），test 未使用。只考察推理时可从 `SpeakerTimeline` 得到的线索：质心相似度差（`review_margin`）、离说话人切换点的距离、所在话轮长度。选择标准：被标记的词中至少 40% 确实归属错误（否则标记失去提示意义），在此前提下尽量提高错误覆盖率。

| 方案 | 标记比例 | 错误覆盖率 | 标记精确度 |
| --- | --- | --- | --- |
| v1：仅 margin 0.05 | 11.5% | 37.1% | 48.1% |
| **v2：margin 0.05 + 切换点 0.25 s（选定）** | **19.9%** | **58.8%** | **44.1%** |
| 再加话轮 < 2 s | 23.2% | 64.7% | 41.6% |
| 仅放宽 margin 到 0.15 | 31.6% | 71.2% | 33.7% |

选定方案在 4 场会议上精确度均 ≥42%，覆盖率 53–70%；加话轮规则的方案有一场低于 40%，且多一个只在 4 场会议上拟合的参数，未采用。`review_margin` 不变，说话人模型配置与版本 `ecapa-ft-v6e16-ahc0.80-ms150-f0.10` 不变，只有合并版本升为 `merge-change-v2`。归属错误中约 84% 位于参考标注的重叠语音内，需要重叠检测才能进一步降低。

## 预测 VAD 输入整理（dev，组件实验）

语音输入换成 C 的 `vad-tinycnn-v2-e6-t0.15-zero-v1`（`SystemCode/models/vad/bundle/runtime.npz`），说话人模型与聚类参数不变，test 未使用。直接输入时每场 1300–2300 个区间，短于 0.5 s 的片段无法嵌入，只能继承相邻说话人或为 `speaker_id=null`，需复核片段占 71%。

在 dev 上扫描停顿连接 0–1 s 和最短片段 0–3 s 两个参数：

| 输入 | DER（collar 0.25 s） | 漏检 / 误检 / 混淆 | DER（collar 0，跳过重叠） | 片段数 | 需复核 | 估计人数 |
| --- | --- | --- | --- | --- | --- | --- |
| 参考 VAD | 16.98% | 11.53 / 0.00 / 5.45 | 8.13% | 1699 | 32% | 3, 4, 4, 4 |
| 预测 VAD，直接输入 | 34.02% | 19.10 / 10.13 / 4.79 | 30.81% | 6959 | 71% | 4, 4, 4, 4 |
| 预测 VAD，连接 ≤0.5 s 停顿 | 35.56% | 13.30 / 16.24 / 6.02 | 33.41% | 2331 | 34% | 4, 4, 5, 5 |
| **预测 VAD，丢弃 <0.5 s（选定）** | **30.99%** | 21.95 / 4.90 / 4.14 | **26.90%** | 2494 | 21% | 4, 4, 4, 4 |

- 连接停顿减少的漏检少于增加的误检，跨切换点的窗口也提高了混淆，连接 ≥0.3 s 时开始多估人数，因此不采用。
- 丢弃短片段主要去掉误检；0.75 s 起漏检增长超过误检下降（1.0 s 时 32.86%，ES2011a 少估 1 人）。连接 0.1 s + 丢弃 0.75 s 为 30.83%，差距在 4 场会议上不显著，且多一个参数，未采用。
- 参考 VAD 下选定规则几乎不改变结果（8.12% → 8.13%）。剩余差距来自 VAD 本身的漏检/误检，以及参考标注把话轮内短停顿也计为语音的口径差异；进一步改进需要 C 的 VAD 侧，或与 C 一起评估平滑。

## C 的 VAD 候选复测与配置复核（dev，组件实验）

C 在 main 82a44eb 提供了 VAD 后处理与 TCN 候选（`SystemCode/models/vad/POSTPROCESSING.md`）。说话人模型、聚类参数与版本 `ecapa-ft-v6e16-ahc0.80-ms150-f0.10-vad0.5` 全部不变，test 未使用。

| VAD 方案 | DER（collar 0.25 s） | 漏检 / 误检 / 混淆 | DER（collar 0，跳过重叠） | 估计人数 |
| --- | --- | --- | --- | --- |
| Tiny CNN 原始（当前默认） | 30.99% | 21.95 / 4.90 / 4.14 | 26.90% | 4, 4, 4, 4 |
| Tiny CNN + 21 帧中值 + 丢弃 <0.5 s | 30.72% | 17.92 / 8.10 / 4.70 | 27.03% | 4, 4, 4, 4 |
| **TCN + 丢弃 <0.5 s** | **23.43%** | 15.48 / 3.83 / 4.12 | **19.16%** | 3, 4, 4, 4 |
| TCN + 21 帧中值 + 丢弃 <0.5 s | 23.74% | 14.91 / 4.47 / 4.36 | 19.69% | 3, 4, 4, 4 |
| CNN+GRU + 丢弃 <0.5 s | 26.65% | 15.34 / 5.45 / 5.86 | 23.33% | 4, 4, 4, 4 |

TCN 每场都最好或接近最好；中值滤波对两种模型都无收益。TCN 下 ES2011a 少估 1 人，与参考 VAD 时相同。TCN 阈值也在这 4 场 dev 上选择。

2026-10-27：C 已把 TCN + 丢弃 <0.5 s 封装为冻结的 `VadService`（main e36b866），说话人模块改用它作为预测 VAD 输入。经该服务在 dev 上复测，DER 与上表 TCN 行逐场一致（23.43%），词级归属 84.44%；说话人配置与版本不变。HTTP 装配仍由 A 完成。

词级归属（AMI 参考词时间，`merge-change-v2`）对 VAD 不敏感：

| 语音输入 | 准确率 | 需复核词 | 错误被标出 | 标记精确度 |
| --- | --- | --- | --- | --- |
| 参考 VAD | 85.08% | 19.9% | 58.8% | 44.1% |
| Tiny CNN | 84.31% | 19.3% | 55.6% | 45.2% |
| TCN + 丢弃 <0.5 s | 84.44% | 19.8% | 60.4% | 47.5% |

预测 VAD 的漏检多在停顿与重叠边缘，词本身很少落在其中，因此词级准确率只降不到 1 pp，远小于 DER 的变化。实际 ASR/CTC 词时间下仍需重测。

在 TCN 输出上又扫描了停顿连接、最短片段、窗口长度、阈值与人数下限。2.0 s 窗口 / 1.0 s 步长 / 阈值 0.78 使三种输入的 DER 降 0.3–1.1 pp（参考 VAD 15.87%、Tiny CNN 30.68%、TCN 22.85%），但词级准确率降 0.3–0.5 pp，复核标记覆盖的错误降 7–8 pp（如参考 VAD 58.8% → 50.7%）；2.0 s 窗口配 0.5 或 0.75 s 步长时单场人数在 4 和 3 之间翻转。差异在 4 场会议上不稳定，且用户看到的是词级转写与复核提示，因此不采用，配置保持不变。

## 最终评估（test，组件实验，2026-10-27）

配置先冻结（提交 1144d4e，speaker lock 与 VAD lock 的 SHA256 记录在本地），再在 test（ES2004a–d，每场 4 人）上只评一次。运行前用同一脚本在 dev 上复现了已知结果（TCN 23.43%、参考 VAD 16.98%）。微调编码器使用锁定配置；预训练编码器保持它在 dev 上选定的阈值 0.82，其余相同。词级归属使用 AMI 参考词时间与 `merge-change-v2`；带真实 ASR 词时间的端到端结果由 A 在整合时给出。

| 语音输入 | 编码器 | DER（collar 0.25 s） | 漏检 / 误检 / 混淆 | DER（collar 0，跳过重叠） | 估计人数 | 词级归属 | 需复核词 | 错误被标 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TCN 预测 VAD | 预训练 | 18.56% | 11.11 / 4.22 / 3.24 | 15.64% | 4, 4, 4, 4 | 85.98% | 13.75% | 47.97% |
| **TCN 预测 VAD** | **微调（选定）** | **17.32%** | 11.11 / 4.22 / 2.00 | **14.27%** | 4, 4, 4, 4 | **87.19%** | 12.34% | 45.03% |
| 参考 VAD | 预训练 | 12.78% | 9.44 / 0.00 / 3.34 | 5.41% | 4, 4, 4, 4 | 86.59% | 13.11% | 45.16% |
| 参考 VAD | 微调 | 12.88% | 9.44 / 0.00 / 3.43 | 5.42% | 5, 4, 4, 4 | 86.35% | 12.46% | 43.58% |

每场 DER（collar 0.25 s，a/b/c/d）：TCN + 预训练 34.69/14.98/13.92/20.88；TCN + 微调 27.09/14.55/13.91/20.15；参考 VAD + 预训练 23.65/9.48/10.10/14.86；参考 VAD + 微调 26.34/8.97/9.97/14.74。

- 主口径（TCN 预测 VAD）下，微调比预训练 DER 低 1.24 pp、词级归属高 1.21 pp，降低的都是混淆。但差距几乎全部来自 ES2004a（34.69% → 27.09%），其余三场差 0–0.7 pp。
- 参考 VAD 下两者基本持平，微调在 ES2004a 多估 1 人（5 人，DER 26.34%）。ES2004a 是最短的一场（17.5 分钟），人数估计对输入变化敏感，与 dev 上 ES2011a 的现象一致。
- 结论：微调在 test 上不劣于预训练，但优势依赖单场会议，不能视为稳定提升。选定模型保持微调版本（按 dev 选定，不因 test 结果更换）。
- test 的 DER 整体低于 dev（17.32% 对 23.43%），漏检（11.11 对 15.48 pp）和混淆（2.00 对 4.12 pp）都更少；这是会议本身的差异，不是调参带来的。
- 预测 VAD 使 DER 比参考 VAD 高约 4.4 pp，其中误检 4.22 pp、额外漏检 1.67 pp。
