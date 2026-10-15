# 固定 dev 失败词诊断

这是 A 第9步独立、显式、仅诊断入口。它不导入 HTTP/default service，不发布新 WordTimeline，不修改 ASR 文字、模型、质量门槛或历史证据。实现放在 experiments，避免向旧 alignment 动态 source identity 增加文件。旧 v1 与来源窗 A/B 的 Python/JSON 源码和 binding 保持原样。

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_alignment_audit.py --output Dataset/runs/alignment/ctc-failure-evidence-v1
```

只能使用已绑定的四场 ES2011 dev 缓存；无 GPU forward、Whisper 重跑、模型/依赖下载、训练、test 访问或新阈值搜索。输出目录必须全新，真实文字、音频及逐词/字符分数只存 ignored Dataset。`summary.json` 为全部成功标记；失败/取消保留部分产物及 `failure.json`，不写成功摘要。执行前冻结 clean commit，完成后校验源 SHA 未变；版本、平台、输入和各产物 hash 均记录。

## 固定证据与抽样

先核验已发布 v1/A/B、native/audio/词身份/版本、全场 emission NPZ、词表 size/SHA 及旧源 hash，才打开 dev reference 正文。全部四场全局 CTC 从缓存精确复算 score/resources/每字符聚合及原轴，直接计算 occupied label-state 的几何/算术/峰值概率及 argmax/blank 占比，检查 `geo <= arithmetic <= peak`。CTC 强制路径不证明真实说出了目标词。

每场每层按 `SHA256(seed|meeting|stratum|word_id)` 排序取前3，合并去重。固定 seed、9层及门槛在 `protocol.py`：unsupported、span/blank、low peak、仅 geo 且最小值 >=.35 / <.35、±10原词内重复失败、global lexical edit 非equal失败、native来源窗局部reference lexical edit非equal失败、passed控制。没有手选成功病例。edit层依赖 reference，明确是 reference-assisted 抽样；样本比例不能外推总体。逐层总体大小和样本分布单列。

参考词按 start/agent/source-index 排序；局部参考取中点落入原 native 来源窗的词，global/local 使用同 frozen ASR normalizer 和 Levenshtein opcodes。保留多 normalized-token 原词 owner。reference 时间来自上游自动 forced alignment，不是人工 gold；重复词 edit path 与重叠语音可能产生歧义。局部/全局不一致、重复、潜在同音、表示限制和位置不稳都保留底层 flags。

无目标 greedy 是同一缓存声学模型的 argmax、连续重复合并、去 blank0、`|` 分词，不是独立真值。exact-near 表示 greedy 同词区间与 raw candidate 区间扩展±.25s有交集，**不是**中点差<=.25s；长/重复词只能提供弱支持。全部 greedy 转写使用 frozen scorer 计 WER，属于当前 emissions/拼窗协议下无LM诊断 decoder，不是新ASR基线或官方benchmark；与Whisper WER的差不能解释成时间误差或因果比例。

support category 是按优先级的互斥规则分箱，不是已确认根因。`threshold_only_suspected` 需同时满足仅geo失败、局部reference词面equal且所有对应中点差<=.2s、v1/A/B raw路径中点spread<=.2s、greedy exact-near；不能仅因放宽后通过便归此类。支持性分类人数不代表已确认ASR错误或门槛应降低。总体 mechanical triggers、底层非互斥 flags、互斥规则分类和分层样本独立报告。

## 固定诊断消融

只在既有 v1 raw 路径上重评，不生成公开词表：原policy；去geo；geo=.20；只去peak负控制；去全部原时长/blank门槛；同时去geo+peak压力控制。其余原OOV/坏路径/原轴检查保留。原geo>=.5蕴含peak>=.2，故只去peak必须新增0。联合压力臂用于暴露低peak群放行及错词/不稳位置风险，不能作为可用策略。新增放行词记录global/local词面、局部参考中点分布、greedy支持与路径稳定性；放行率不是准确率。

## 8窗 reference-text paired oracle

每场排除首/尾来源窗，至少20支持的ASR词及20参考词完整位于2s core，再按 `SHA256(seed|meeting|oracle|source_index)` 取2窗。选择与边界规则在看正式结果前冻结。使用同缓存 A 的完整 valid-conv RF 支持子集；原ASR targets需精确复现已发布 A 每词/字符 diagnostics 与CTC score/resources。随后将中点属于窗口的排序参考词作为**私有组件干预**目标，同归一化/门槛，不修改真实ASR输入或公开时间。

比较局部lexical equal且参考interval完整落在 `[source+2,end-2]` 的pairs；单列两目标内唯一token且equal block>=3的context子集，再单列其中无其它speaker正区间重叠的子集。边界参考词计数排除于比较，未更改reference。AMI重叠说话按start排序可能无法由一条单调CTC路径表达；oracle未恢复不能直接归因声学模型故障，恢复也不是系统改善。

## 本地人工复核材料

每个固定样本展示完整native来源窗、raw candidate和局部/全局matched reference±2s精确PCM、ASR/reference/greedy上下文及逐字符分数；8个oracle窗也展示完整材料。HTML逐meeting生成，文本转义。没有主观听音，不声称人工确认；需要人实际回听后才能进一步判别。脱敏报告只摘录数字及hash，真实文字和音频不提交。
