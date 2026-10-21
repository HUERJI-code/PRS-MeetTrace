# ECAPA-TDNN 说话人模型

负责人：B。在 C 的预测语音区间内滑窗提取 ECAPA 嵌入，用余弦平均链接层次聚类（AHC）估计人数并生成匿名 `SpeakerTimeline`，再交给转写合并。系统自行估计人数，推理时不输入真实人数、AMI reference 或耳麦通道。

## 代码位置

| 位置 | 内容 |
| --- | --- |
| `SystemCode/backend/meettrace_backend/diarization/` | 滑窗、AHC、最小说话人合并、复核标记与 `SpeakerDiarizationService`（实现编排的 `SpeakerService`）；只依赖 numpy/scipy |
| `SystemCode/models/speaker/meettrace_speaker/embedder.py` | 哈希校验的离线 ECAPA 嵌入器与 `build_service()`；torch/SpeechBrain 延迟导入 |
| `SystemCode/models/speaker/model.lock.json` | 预训练快照 commit/哈希、选定微调权重哈希、冻结聚类参数与服务版本 |
| `SystemCode/backend/meettrace_backend/transcript/` | 词级说话人归属与分段的 `TranscriptMergeService`（实现 `TranscriptService`） |
| `SystemCode/tests/test_diarization.py`、`test_transcript_merge.py` | CI 离线测试：合成音调/频谱假嵌入器与合成词/说话人时间轴，按编排合并规则校验，不需要模型或 AMI |

样本准备、微调训练、DER 评估脚本和逐轮记录按项目规则保留本地（`SystemCode/experiments/`、`Dataset/local-research/speaker/`），最终课程提交包另行收录。

## 模型与获取

- 预训练：[speechbrain/spkrec-ecapa-voxceleb](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb)，Apache-2.0，固定 commit `0f99f2d0ebe89ac095bcc5903c4dd8f72b367286`，5 个文件放在 `Dataset/checkpoints/speaker/pretrained/`，加载前逐个核对 lock 中的 SHA256。`hyperparams.yaml` 内的 Hub 路径被覆盖为本地目录，运行时不联网。
- 微调：在共享划分 train（ES2002/ES2005，8 名物理说话人）的单人非重叠片段上，以 AAM-softmax 微调 embedding model（冻结前 2 个 block 与 BatchNorm 统计，说话人均衡采样）。选定权重 `Dataset/checkpoints/speaker/ecapa-ft-v6/epoch-16.safetensors`，SHA256 见 lock。权重不进 GitHub，需向 B 获取后放到该路径；哈希不符即拒绝加载。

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

speaker = build_service(REPOSITORY, device='cuda:0')   # SpeakerDiarizationService
# Services(versions=Versions(..., speaker=speaker.version, ...), speaker=speaker, ...)
```

需要把 `SystemCode/backend`、`SystemCode/data`、`SystemCode/models/speaker` 加入 import path（pytest 已配置）。服务输入只有 `Recording` 与预测 `SpeechIntervals`，输出原录音秒时间轴上的 `SpeakerTimeline`，版本 `ecapa-ft-v6e16-ahc0.80-ms150-f0.10`，不得以 `mock-` 开头。循环内调用 `context.check()` 支持协作式取消。

处理规则：

- 窗口 1.5 s、步长 0.75 s，仅在语音区间内切；末窗右对齐覆盖尾部。短于 0.5 s 的区间不单独嵌入。
- AHC 余弦距离阈值 0.80；拥有语音少于 min(150 s, 窗口语音总长 10%) 的簇并入最近簇，人数即剩余簇数。10% 上限防止短录音中的真实说话人被 150 s 绝对下限合并。
- 每个窗口归最近质心；最近与次近质心相似度差 < 0.05 标 `uncertain`。无窗口短区间在 1 s 内继承相邻说话人并标 `uncertain`，否则 `speaker_id=null`。两者都 `needs_review=true`。
- 标签按首次出现编号为 `Speaker 1`…，只在本录音内有效。单通道聚类不检测重叠说话，`overlap` 恒为 false；无语音返回空列表。

## 转写合并（TranscriptService）

`SystemCode/backend/meettrace_backend/transcript/` 的 `TranscriptMergeService` 实现编排的 `TranscriptService`，把 A 的 `WordTimeline` 与本模块的 `SpeakerTimeline` 合成 `TranscriptResult`，版本 `merge-overlap-v1`。只依赖公共 DTO，不需要模型：

```python
from meettrace_backend.transcript import TranscriptMergeService

transcript = TranscriptMergeService()
# Services(versions=Versions(..., transcript=transcript.version, ...), transcript=transcript, ...)
```

- aligned 词归属到与其时间重叠最多的说话人区间；另一说话人覆盖该词 ≥30% 标 `overlap`；所属区间需复核则词 `uncertain`；不在任何区间内的词在 0.5 s 内继承最近说话人并标 `uncertain`，否则 `speaker_id=null`。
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
- 预测 VAD 的误检/漏检会直接传给本模块；端到端 DER 与人数尚未测得。
- 词级归属组件检查（dev，AMI 参考词时间 + 参考 VAD）准确率约 83–86%，约 9–14% 的词被标为需复核，只覆盖 1/3–1/2 的归属错误；实际 ASR/CTC 词时间与预测 VAD 下需重测。
