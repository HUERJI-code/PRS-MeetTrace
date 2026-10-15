# A 第9步：独立词级时间对齐

这是 A 负责的固定预训练对齐依赖，不新增第四个团队训练模型。`meettrace_alignment.runtime.CtcAlignmentService` 实现第7步 `AlignmentService`；输入只有标准音频、预测 `SpeechIntervals`、`Recognition`、目标 revision 与协作 Context。忽略 speech 裁剪，完整识别词序做全局 CTC 对齐，保持原 `word_id/text/order/model_version`，独立 `alignment_version`；失败词双 null/failed。不接 HTTP 模型生命周期，health.processing_ready=false。

## 固定模型与环境

[Meta 官方模型](https://huggingface.co/facebook/wav2vec2-base-960h/tree/3753a16ee0fc3ab174ea2fb3396135ae148440a6) `facebook/wav2vec2-base-960h`，revision `3753a16ee0fc3ab174ea2fb3396135ae148440a6`，Apache-2.0，16kHz English、LibriSpeech 960h；不是会议领域训练或词边界人工标注模型。model.lock.json 固定7文件 size/SHA；safetensors 377607904bytes、SHA `45cdc96b933cc12e80265ae18fd251e00bdcb2ed15ee2b32b226d368eb6dab0b`，来自上游 LFS metadata；其余 checksum 为固定 revision 本地观察值。模型卡/归属保留于 cache。

只用仓库 `.venv` 已装 torch2.10.0+cu128、Transformers4.57.6、safetensors0.7.0、NumPy2.3.4；不新增全局依赖、不改 Whisper cache。float32 CUDA:0/eager，显式不做 CPU/模型 fallback；没有可用 CUDA 则失败。所有模型 import 在 Runtime 构造时执行，普通 CI 无权重/GPU/AMI。

[Transformers Wav2Vec2 文档](https://huggingface.co/docs/transformers/v4.57.1/en/model_doc/wav2vec2)约定 raw float PCM 输入及 CTC 输出，group-norm base processor 不传 attention_mask。本实现单窗不 padding；不依赖 FlashAttention、torchaudio 或 WhisperX。[TorchAudio 2.8 官方说明](https://docs.pytorch.org/audio/2.8/tutorials/ctc_forced_alignment_api_tutorial.html)其 forced alignment API 在2.8弃用、2.9移除，所以用 NumPy 标准 CTC Viterbi。

固定 checkpoint 没有训练专用 `masked_spec_embed`。Transformers4.57.6 会因默认 mask_time_prob 构造随机参数；[官方实现](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/wav2vec2/modeling_wav2vec2.py)中它只用于 SpecAugment。显式推理 override：mask_time_prob=0、mask_feature_prob=0、apply_spec_augment=false，纳入 POLICY/identity 和实验 effective 配置，`.eval()`、不传 mask indices。仍严格要求 output_loading_info 的 missing/unexpected/mismatched/error 全空，不接受随机补权重。

## 时间与失败策略

16k mono PCM16 原音频秒轴。每26秒 core 加左右2秒声学 context，最大30秒；crop 起点为320样本整数倍。根据锁定卷积 kernel/stride 推导 RF=400、stride=320，每帧中心 `crop_start+(RF-1)/2+j*stride`，只保留中心属于本 core 的帧，核验拼接后等于整录音 valid 卷积全局网格；不把 N/T 拉伸到完整时长。词边界取首末 label 帧中心 ±160样本并裁到传入原 duration；不补末尾伪帧。小于 RF 的音频不进模型，词 failed/no_ctc_path。标准化允许0.5样本量化和 PreparedAudio 的极短 min-one-sample 规则。

识别词只为 CTC 规范化：ASCII字母大写、弯撇号统一，去边界 ASCII 句读但保留撇号；内部只支持字母/合法撇号。数字、混合数字、emoji、重音或内部未知字符整词 failed，不以剩余部分成功冒充整词。原词/ID始终保留；纯标点 failed。unsupported 词不送 CTC，其余词用 `|` 分隔，重复字符遵循必须间隔 blank 的标准路径。

全 Recognition 做标准 blank/label CTC Viterbi，float64累计分数/checkpoints、512帧 checkpoint/recompute 回溯，稳定平局优先 stay、step1、step2，终点 blank 优先。分配前逐词限制100000 states、8e9 frame-state cells、估算 DP 内存256MiB；该预算不包括模型/emissions。超限明确报错，不发布成功 summary。每16帧及回溯检查 Context；默认 CLI deadline6小时，pipeline 沿用调用者 deadline。CUDA kernel、模型载入和单次文件 hash 不是可硬终止 worker；Runtime 还设置 torch deterministic/seed/TF32，进程内其它模型需考虑全局设置。

候选必须满足每字符 posterior 几何均值>=0.50、峰值>=0.20、label占用<=0.50秒，词 span<=2.0秒、词内相邻字符 blank<=0.30秒，否则 failed。门槛预先冻结，不是校准置信度，也不证明该词说过。强制路径会把错误/重复/幻觉词匹配到别处；遗漏词不会被恢复。`aligned` 仅是通过 heuristic 的候选，不能声称准确词边界。原始候选/字符分数/全部失败原因留 ignored diagnostics，公共 schema 不增加字段。音频、词身份、版本与公开输出重新验证，前后核验音频 SHA；无可行路径全部可支持词 failed。

## 命令与对接

仓库根运行，任意 cwd 亦支持绝对脚本路径。输入/输出/权重都在 ignored Dataset，禁止覆盖已有输出目录。

```powershell
.venv/Scripts/python.exe SystemCode/models/alignment/run.py download
.venv/Scripts/python.exe SystemCode/models/alignment/run.py validate
.venv/Scripts/python.exe SystemCode/models/alignment/run.py smoke --output Dataset/runs/alignment/new-smoke
.venv/Scripts/python.exe SystemCode/models/alignment/run.py dev --output Dataset/runs/alignment/new-full-dev
.venv/Scripts/python.exe SystemCode/models/alignment/run.py align --recording Dataset/input.recording.json --recognition Dataset/input.recognition.json --asr-version whisper-small-native-e2e0677b26d243e0f8d30b5e --revision 1 --output Dataset/runs/alignment/new-single
```

`align` 的 recording/recognition JSON 遵循内部严格契约，normalized_path 相对仓库根或绝对 Dataset 路径；预检身份/版本/revision/PCM后才载入 GPU。调用服务时将 `SystemCode/models/alignment`、`SystemCode/models/asr`、`SystemCode/backend`、`SystemCode/data` 加入 import path，构造 `Runtime(context)`，再 `CtcAlignmentService(runtime, expected_asr_version)`，将 `.version` 填 `Services.versions.alignment`。它不管理模型队列/HTTP ready 状态，不自动注册其余真实服务。

dev 使用 `dev.binding.json` 严绑定已提交 native_full_dev 报告、其 ignored 原 summary、manifest、ASR config/model、audio/reference index metadata、各预测 canonical SHA、完整 PCM/212个无重叠原窗。metadata阶段可读取参考索引和预期 SHA，绝不读取 reference/scoring/XML 正文；交给执行层的 BoundInput 只含 Recording、Recognition、原 ASR chunk text/sample bounds。不重跑 ASR；固定 native-timestamp-seek-v1 的38.0598% WER保持原计分token口径，与 Recognition text.split() 对象数不同。对齐不改善 WER。

smoke 的10个固定窗 ID 来自旧 audit-v8 的困难/低D控制诊断 metadata，选择具有参考辅助性质；SHA仅记选择来源，runner不重新打开含参考内容的 audit。执行仅原 ASR 30秒 PCM 与该窗 native 文本，原 word_id 保留，裁片候选显式加精确 start_sample/16000 还原原轴。它与全录音全局路径不同，不作为corpus benchmark。HTML有 escaped 原 ASR 文本与音频控件，未声称已主观听音。

dev 在发布所有 WordTimeline后才可另做 reference 诊断；参考词时间来自上游自动 forced alignment，并非人工 ground truth。本 runner 不读取正文。另统计全局候选是否完全偏离其 native 输入来源窗及偏移量，仅用于观察，不移动候选或调门槛。真实产物、失败/取消部分证据保留 Dataset；成功最后发布脱敏数字/hash summary，源码在运行中改变则失败，不发布成功标记。Windows sandbox 若不允许硬链接发布，需以本机授权权限执行；best-effort failure记录也可能因同一权限失败，不能把无summary目录当成功。

`test_ctc_alignment.py` 用原创 PCM/logits/stub、独立枚举路径 oracle 验证最优分数与 collapse、重复字、checkpoint/tie、全局网格、失败门槛、OOV/空/极短、身份/hash/取消/坏输出、输入预检、reference正文隔离与部分失败无summary。普通 CI 不下载权重、运行GPU或读取AMI。

正式四场dev结果与局限见[实验报告](../../experiments/ctc-word-alignment-dev.md)及[脱敏汇总](../../experiments/ctc-word-alignment-dev.summary.json)：13307原词、5530候选/7777failed，13个候选完全偏离其native来源窗（最大12.14246875秒）。这不是词时间准确率；ASR WER保持38.0598%。

另有显式[来源窗A/B对照实验](WINDOW_COMPARISON.md)：同模型/门槛，以完整RF支持的来源窗限制DP，以及真实原窗PCM裁片两臂分离比较；不自动替换本v1服务。使用独立run_window_comparison.py infer/diagnose，预测全部发布后才能另读reference作诊断。
# 失败词诊断入口

固定 dev 缓存的分层失败词证据、诊断门槛消融与 reference-text 组件 oracle 位于 [experiments/meettrace_alignment_audit](../../experiments/meettrace_alignment_audit/README.md)。它不改变本模块 v1 服务、公开词表或来源窗实验 identity。

## 当前模型与Robust-Libri对照

显式固定模型对照位于[独立实验入口](../../experiments/meettrace_robust_alignment/README.md)，正式结果见[对照报告](../../experiments/ctc-robust-libri-comparison.md)。使用同ASR文字/CTC/质量门槛，先107固定词的81来源窗、再四场全局dev；coverage上升同时保留新增偏离与候选损失，不自动替换本v1默认服务或改变历史identity。

## Robust原来源窗与19例偏移审计

后续唯一[原native来源窗实验](../../experiments/meettrace_source_alignment/README.md)重建全部19例全局越源证据，再固定125词/86窗、完整212窗/13307词；使用原Robust Runtime/CTC/门槛，独立版本，不替换本v1默认。完整收益/参考近候选损失、重复实例歧义及后续转向Whisper微调的理由见[审计与对照报告](../../experiments/ctc-native-source-robust.md)和[安全汇总](../../experiments/ctc-native-source-robust.summary.json)。来源containment为构造性质，不是准确率；真实文本/PCM仅在ignored Dataset，未人工回听。
