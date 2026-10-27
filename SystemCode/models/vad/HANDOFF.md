# C → A/B：VAD 候选服务交接

本接口适用于原 Pipeline 与 A 未发布的本地 turn/segment 候选；候选真实链仍被缺失 B/C 资产阻断，未做端到端验收。 参见[处理路线、调用前提与验证边界](../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

## 已提供

`meettrace_vad.runtime.build_service(model_path)` 返回可调用的 VAD 服务，
符合 `VadService(Recording, Context) -> SpeechIntervals`。
`service.version` 为 `vad-tinycnn-v2-e6-t0.15-zero-v1`，必须登记为 `Services.versions.vad`。
不读取 AMI 标注、真实人数或转写；只读取 `Recording` 中的标准音频。

运行依赖为现有后端的 NumPy 和公共契约，无需 PyTorch、CUDA 或联网下载。
PyTorch 2.10.0 仅用于从本地训练 checkpoint 重新导出模型。
CPU 推理固定 20 ms 帧、40 维 log-Mel、训练集标准化、9,025 参数 CNN、阈值 0.15。
数字全零 PCM 帧强制判为静音；不添加平滑、填洞、最短语音过滤。

## 模型文件

2026-10-25 经用户明确授权，推理权重已随仓库提供，见 [bundle 说明](bundle/README.md)。可直接加载 `SystemCode/models/vad/bundle/runtime.npz`，或按说明复制到以下既有本地路径：

- `Dataset/checkpoints/vad/cnn-v2/runtime.npz`
- SHA256：`20a3649c85e75b8a38c14fd041fe4c4e5c8b11c7aed209803040457b74c6e0a5`

仓库内的 [model.lock.json](model.lock.json) 固定版本、权重校验值、来源 checkpoint 和阈值。
初始化失败时不能自动使用模拟服务或能量基线。缺失文件、错误 hash 或坏数组均明确失败。
需要重新导出时，安装 PyTorch 2.10.0，并使用 C 的 `model.pt`：

```bash
python SystemCode/models/vad/export_model.py --checkpoint Dataset/checkpoints/vad/cnn-v2/model.pt --output Dataset/checkpoints/vad/cnn-v2/runtime.npz
```

导出器同时检查原 checkpoint 和输出 hash，拒绝覆盖不同内容。
原 checkpoint SHA256 为 `a52400964337e097a03a040f59fccb2f6555af0fcad79f6fbb4daebfb645fea1`。

## A：注册到已有真实服务集合

将 `SystemCode/models/vad` 与 `SystemCode/backend` 加入 Python import path。
应用初始化时加载一次，不在每个请求中重新加载；可以复用同一只读模型服务。
以下示例中的 `real_services` 指 A 已组装的真实六服务集合：

```python
from dataclasses import replace
from pathlib import Path
from meettrace_vad.runtime import build_service

vad = build_service(Path('Dataset/checkpoints/vad/cnn-v2/runtime.npz'))
services = replace(
    real_services,
    vad=vad,
    versions=real_services.versions.model_copy(update={'vad': vad.version}),
)
```

相对模型路径以当前进程目录解析，应用应使用自己的仓库路径配置。
不能把此真实版本混进 `demo=True` 的 mock 服务集合。
本次未修改 `create_app`、HTTP worker、数据库或 health；完整模型生命周期由 A 接入。

## B：使用预测区间

在 A 的编排中接收 `SpeechIntervals`，沿用原录音秒时间轴。
独立测试时可调用 `speech = vad(recording, context)`，再传入现有说话人服务。
输出区间有序、不重叠、不越界；空语音为 `intervals=[]`；相邻阳性帧合并。
小于一帧的尾部保留真实终点；没有因删除静音而重置时间。

## 独立音频推理

输入必须是已准备好的 16 kHz mono PCM16 WAV，不负责上传容器解码。
路径参数按调用目录解析，脚本自身可从任意目录调用。

```bash
python SystemCode/models/vad/run_inference.py --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --model Dataset/checkpoints/vad/cnn-v2/runtime.npz --meeting-id ES2011a
```

stdout 输出公共 `SpeechIntervals` JSON；失败为非零退出码，不输出伪成功结果。
`--timeout` 默认为 120 秒，允许范围 (0,120]。

## 校验、资源和局限

- 校验 Recording 身份、样本数/时长、WAV 头和完整音频 SHA256；校验与解码使用同一打开的文件。
- 最长 3600 秒，输入大小有界；按 4096 帧加四帧上下文分块，不一次加载整场音频特征。
- 在 hash 读取、各推理块和网络层之间调用 `context.check()`。
- deadline/取消为协作式，不能硬中断单次 NumPy/BLAS 调用；不提供独立进程内存限制。
- NumPy 数组使用只读权重；无全局线程数修改、网络请求、状态或数据库写入。
- 4 场 dev 上与原 PyTorch 模型的所有最终区间完全一致；test 未评估。
- 候选按 dev F1 选择，降低了能量基线的误检，也降低召回率。接入 ASR/说话人后须检查漏检短回复的代价。
- 纯数字静音已验证为空；这不代表所有低能量噪声都能正确判静音。

## 验证入口

```bash
python -m pytest SystemCode/tests/test_vad_service.py SystemCode/tests/test_vad_baseline.py SystemCode/tests/test_public_contracts.py -q
```

100 项离线测试通过；CI 用原创 PCM 和合成权重，无需下载真实权重。
真实权重导出、四场 dev 区间一致性和 CLI 已单独本地验证，记录保留在 ignored Dataset。
原有 macOS 音频 HTTP worker 兼容性问题不在本次修改范围，不能宣称全量端到端验证通过。

## 实验候选权重（用户授权共享）

TCN 与 CNN+GRU 的最佳权重、网络定义、CPU/CUDA 加载与独立推理入口已提供，见 [candidates 使用说明](candidates/README.md)。它们可以用于组员推理或继续训练，尚未替换上述生产 CNN 适配器。

## 2026-10-26 下游碎片问题

已提供可选中值/短段/短间隙后处理、独立版本及TCN公共区间导出，见 [后处理与B对照接入](POSTPROCESSING.md)。原默认不变；请勿把开发集帧级改善表述为已完成DER验收。

## TCN 正式服务封装（2026-10-27）

A 可显式选择以下服务；Tiny CNN 原入口与 lock 顶层字段继续保留。TCN 的独立条目在
`model.lock.json` 的 `tcn` 中，固定 epoch 6、threshold 0.075、原始权重及来源 SHA256，
以及服务内部的 `min_speech_sec=0.5`（严格删除短于 0.5 秒；不做中值或填隙）。

先安装后端依赖与 `requirements-tcn.txt`（PyTorch 2.10.0；CPU 可用官方 CPU wheel）：

```python
# 将 SystemCode/models/vad 和 SystemCode/backend 加入应用模块搜索路径。
from meettrace_vad.tcn_runtime import build_service

vad = build_service()  # 默认读取仓库自带 candidates/tcn.npz，CPU 推理
# 也可 build_service(model_path, device='cpu') 显式指定同 SHA256 的权重。
speech = vad(recording, context)  # Recording, Context -> 公共 SpeechIntervals
# 装配 Services 时登记 versions.vad = vad.version
assert vad.version == 'vad-tcn-e6-88f1e1f91e5f-pp-18a250677939'
```

输出使用原录音秒时间、半开区间，meeting_id 和 duration 保持一致。调用方无需再次
删除短段；B 相同的 0.5 秒过滤是幂等的。不能额外套用不同平滑策略却沿用此版本。
模型一次构建、推理复用；不导入实验脚本、读取标签或下载模型，不自动注册 HTTP。

输入校验复用 CNN：重验 Recording、音频 SHA256、16kHz mono PCM16、样本数/时长、
完整读取和最长一小时。每 4096 帧以 31 帧 halo 推理，匹配候选 CLI 的边界策略；
服务不增加 CNN 的数字零帧规则。短段过滤在完整时间轴上进行，不在块边界分别过滤。
权重缺失、校验和错误、数组名称/shape/dtype/有限值或标准化异常均显式失败，无回退。

取消/超时为 Context 合作式检查：哈希读取、音频块、模型调用前后及后处理前后检查；
单次 PyTorch/NumPy 运算不能中途强杀。CUDA 可显式选用但 C 未在 GPU 上验证，
由 A 在部署主机验证运行时与资源预算；默认 CPU 不改变进程全局线程数。
Tiny CNN 无需安装 PyTorch，只有构建 TCN 才加载其依赖。
