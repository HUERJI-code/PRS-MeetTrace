# C → B：VAD 后处理与 TCN 对照接入

2026-10-26。已根据预测VAD使DER上升的反馈增加显式后处理。原CNN默认行为、权重和model.lock不变；新方案尚待B的真实说话人DER验收，不宣称已经降低DER。

## 建议复测顺序

1. 原CNN不平滑 + B已有0.5秒过滤，作为当前基准。
2. **TCN阈值0.075 + VAD删除<0.5秒区间**，优先候选。
3. 原CNN阈值0.15 + 21帧中值 + 删除<0.5秒区间，作为保持CNN的候选。
4. TCN + 21帧中值 + 删除<0.5秒区间，作为减少碎片的补充候选。

冻结B的ECAPA权重、聚类配置、人数估计和DER评分口径，比较collar0.25秒的漏检/误检/混淆及每场人数。不得把帧级F1换算成DER。参考VAD仅用于独立oracle组件对照，不输入实际推理。

## CNN：原服务的可选包装

```python
from meettrace_vad.runtime import build_service
from meettrace_vad.postprocessing import Postprocessing, PostprocessedVadService

raw_vad = build_service(cnn_model_path)
vad = PostprocessedVadService(raw_vad, Postprocessing(
    median_frames=21, max_gap_sec=0.0, min_speech_sec=0.5,
))
# vad(recording, context) -> SpeechIntervals
# A须把vad.version登记到Services.versions.vad；不要沿用raw_vad.version。
```

也可从仓库根导出公共区间JSON：

```bash
python SystemCode/models/vad/run_inference.py --model SystemCode/models/vad/bundle/runtime.npz --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --meeting-id ES2011a --median-frames 21 --min-speech-sec 0.5
```

不传后处理参数时完全保持既有原始版本；全部处理在推理后完成，输入仅音频和预测结果，不读参考标签。

## TCN：先用独立CLI接入B评估

安装[candidates说明](candidates/README.md)中的可选PyTorch依赖，运行：

```bash
python SystemCode/models/vad/candidates/inference.py --model tcn --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --meeting-id ES2011a --min-speech-sec 0.5
```

追加 `--median-frames 21` 得到中值候选；删除 `--min-speech-sec` 得到原TCN对照。GPU主机可追加 `--device cuda`，C本机未验证CUDA。`--meeting-id` 使stdout输出公共SpeechIntervals，可保存JSON后交给已有speaker服务：

```python
from pathlib import Path
from meettrace_contracts import SpeechIntervals
speech = SpeechIntervals.model_validate_json(Path(candidate_json).read_text())
# recording必须是同一会议、同一标准音频，duration与原时间轴一致。
result = speaker(recording, speech, context)
```

这是B独立评估入口；TCN仍未注册完整HTTP生命周期，不能将TCN区间版本冒充CNN版本。TCN权重已在Git内，无需下载本地实验checkpoint。

## 精确定义与B现有过滤的关系

- 中值：奇数帧窗，20ms每帧；21帧覆盖420ms，左右各10帧（200ms）上下文，边缘复制；离线非因果。
- 顺序：中值 → 填内部短间隙 → 删除短语音。仅填两侧都有语音且长度≤max_gap_sec的内部间隙，不向录音外延伸。
- 删除严格短于min_speech_sec的区间；保留恰好0.5秒的区间。尾帧按真实样本数计时。
- 推理版本包含策略哈希，参数变化产生新版本。不会原地改写输入。
- 默认 `median_frames=1, max_gap_sec=0, min_speech_sec=0`。候选暂不额外填隙，避免跨说话人边界及误检增加。
- B当前 `bridge_gap_sec=0, min_speech_sec=0.5` 可保持作为同条件对比；VAD已删除<0.5秒后再经过相同过滤是幂等的。不要在两边设置不同填隙策略后仍称同配置。
- 不做短片段过滤的方案仍应记录B过滤前后统计。VAD区间数不同于SpeakerTimeline切分后的区间数，不可直接对比。
- 中值也可能消除真实短回复或填上短停顿；本次开发集趋势不保证其它会议一致，需同时观察每场召回、DER、人数和边界错误。

## 证据与交付边界

C已在固定ES2011a–d上对原CNN/TCN、4种中值窗、4种间隙和4种最短片段做128组开发集对照，并保存逐场原始计数。test未读。独立实验脚本、网格结果和可供B复测的8方案×4会议区间包保留本地，由C交付；不将逐轮实验报告混入项目报告。

本机缺少B的选定微调权重及其DER评估脚本，因此未运行新方案的真实DER。B复测时请回传代码版本、VAD model_version、speaker版本、collar/overlap口径、各会议P/R/F1和DER分解。新后处理默认关闭，等待联合验收再冻结默认配置。

2026-10-27 更新：TCN 已提供正式 `VadService` 构建入口，见
[TCN 服务交接](HANDOFF.md#tcn-正式服务封装2026-10-27)。上述“仅独立 CLI”的限制
已由服务封装解除；HTTP 生命周期仍须 A 显式装配。固定服务内部完成 0.5 秒过滤。
