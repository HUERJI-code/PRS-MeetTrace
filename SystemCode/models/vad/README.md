# 轻量 VAD 模型（C）

C VAD 已独立交付；A 未发布的本地候选先在 CPU 调用该服务，需选定 runtime.npz，不能用参考 VAD 替代真实链验收。 参见[处理路线、调用前提与验证边界](../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

C1 已提供共享标签导出、能量阈值基线、dev 阈值选择和统一帧评分入口。
真实 AMI train/dev 标签与能量基线评价已完成；轻量 CNN 首批训练和 dev 选择已在本地完成。
显式 HTTP 生命周期与真实下游已接入并完成有限功能验证；广泛质量评价另行验收，test 未用于模型选择或评分。
运行服务复用后端固定的 NumPy 依赖；训练和模型导出使用本地可选 PyTorch。Python 3.11+。

## 数据与评分口径

使用 [共享数据](../../data/README.md) 的 `SharedDataset`：train 为 ES2002/ES2005，
dev 为 ES2011，test 为 ES2004，各保留 a/b/c/d。音频与 reference 均经过共享读取器的
hash、来源及划分校验；不重新随机拆分帧。克隆不包含 Dataset，需要先准备共享数据。

- 输入：16 kHz、mono、PCM16，保留原录音时间轴，最长 3600 秒。
- 帧：320 samples（20 ms），步长也是 320，不重叠；最后不足一帧的样本仍保留。
- 标签：取每帧实际覆盖区间的中心，判断是否位于 `vad_reference_union` 的半开区间。
  参考为含 lexical 内容的 transcriber segment 并集，包含段内停顿、排除纯 nonlexical 段；
  不是精确音素边界。尾帧按实际长度计算中心。
- 能量：PCM 除以 32768 后计算均方功率，再取 `10*log10(power)` dBFS。
  纯数字静音是负无穷；预测只读取波形，不读取参考标签。
- 预测：帧能量大于等于阈值即为语音，相邻语音帧合并；不添加平滑、填洞或最短语音过滤。
  区间末端裁到真实样本数，静音输出空列表；20 ms 内短回复可能漏检，需后续分析。
- 评分：逐帧 TP/FP/FN/TN，所有帧等权（包括尾帧）。输出每场和跨会议累计计数的
  micro Precision/Recall/F1；不平均各场 F1。分母为零时输出 null，保留原计数。
- dev 网格：-100 至 -10 dBFS，步长 2。按 micro F1、Recall、较低阈值依次打破平局。
  首轮 -60 至 -10 dBFS 的最优点落在下界，因此扩展范围并保留首轮记录。test 不参与选择。

## 运行

在仓库根目录、已安装后端 requirements-ci.txt 的环境中运行。入口支持任意工作目录，
相对路径始终锚定仓库；输出必须位于 ignored Dataset 内。以下步骤不自动下载数据。

```bash
python SystemCode/models/vad/run.py labels --split train --output Dataset/local-research/vad/train-labels.json
python SystemCode/models/vad/run.py labels --split dev --output Dataset/local-research/vad/dev-labels.json
python SystemCode/models/vad/run.py tune --split dev --output Dataset/local-research/vad/energy-selection.json
python SystemCode/models/vad/run.py evaluate --split dev --selection Dataset/local-research/vad/energy-selection.json --output Dataset/local-research/vad/energy-dev.json
```

模型/阈值冻结后才执行最终 test：

```bash
python SystemCode/models/vad/run.py evaluate --split test --allow-test --selection Dataset/local-research/vad/energy-selection.json --output Dataset/local-research/vad/energy-test.json
```

`labels` 仅允许 train/dev；`tune` 仅允许 dev。评价检查 selection 的划分、manifest 与帧策略，
并复用固定阈值。显式 test 开关不能替代实验纪律：不得看过 test 后继续调参。
标签文件保存会议、系列、split、音频 hash、样本数、0/1 标签及类别计数；帧 i 的起点为 i*320。
评价文件保存阈值、策略、音频 hash、原秒时间区间与指标；不保存录音和转写正文。
产物不可覆盖：相同结果可复用，不同配置请使用新文件名。

## 验证与后续交接

```bash
python -m pytest SystemCode/tests/test_vad_baseline.py -q
```

测试使用原创 PCM 和共享数据的小型 XML 夹具，覆盖静音、短语音、长静音后时间位置、尾帧、
半开区间、坏音频、指标分母、共享划分、dev 选择、test 限制和跨目录 CLI。
不下载 AMI、训练模型或调用摘要 API；合成测试结果不代表真实性能。

C2 本地已用相同标签和评分口径完成 9,025 参数的轻量 CNN 训练，dev 选择候选版本。
40 维 log-Mel、train-only 标准化、固定随机种子、6 epochs；候选模型位于
`Dataset/checkpoints/vad/cnn-v2/`，带数字静音规则的候选说明为 `model-guarded.json`。
原始网络的数字静音边界误检已记录；本地推理对全零 PCM 帧强制判静音，dev 指标复核不变。
模型尚待下游联调，不据此宣称最终测试效果。
实验及逐轮结果留在 `Dataset/local-research/vad/` 与 `SystemCode/experiments/`；
模型权重放 `Dataset/checkpoints/vad/`。选定模型的运行代码与必要回归测试进入仓库。
VAD 服务交接时按 [编排协议](../../backend/meettrace_backend/pipeline/README.md) 实现
`VadService(Recording, Context) -> SpeechIntervals`，声明版本并支持取消。
`run.py` 保留独立基线工具；`run_inference.py` 与 `meettrace_vad.runtime.build_service` 已提供真实候选推理。
模型加载、版本注册、A/B 对接、取消语义和限制见 [服务交接](HANDOFF.md)。HTTP 生命周期仍由 A 集成。

本机 macOS 的共享数据准备使用本地实验适配调用相同解码器，并通过原有 validate 复核。
原生产音频 worker 的 Linux/Windows 支持范围未改变；该本地适配不提供进程级内存或 deadline 保证。

2026-10-27：已补充 `meettrace_vad.tcn_runtime.build_service`，固定 TCN epoch6、阈值
0.075 与内部 0.5 秒短段过滤，提供公共 VadService 和可登记的版本。使用 PyTorch，
安装与 A 装配方法见 [服务交接](HANDOFF.md#tcn-正式服务封装2026-10-27)。
