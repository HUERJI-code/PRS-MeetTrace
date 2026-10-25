# 给 GPU 组员：MeetTrace VAD 的 RTX 5090 训练计划

日期：2026-10-25。负责人 C；GPU 组员负责运行和回传，A/B 负责后续真实流程联调。本文件是待执行计划，不是已完成的 GPU 实验报告。

## 目标与优先级

利用 GPU 做多随机种子、适度扩容和数据增强对照，检查当前提升是否稳定。当前网络很小，原 CPU 首轮训练只需几十秒；5090 不一定让小模型更快，价值主要在增加对照实验，不能靠扩大网络弥补数据不足。

已有单seed dev结果：Tiny CNN 9,025参数，F1 89.95%；TCN 12,769参数，F1 94.54%；CNN+GRU 8,449参数，F1 93.66%。这些是开发集选择后的结果，不能当独立测试成绩。优先继续 TCN；CRNN 纯数字静音仍有误检，先作对照。

## 1. 开始前从 C 获取什么

更新：TCN/CRNN 最佳权重与可训练网络定义已获授权随 Git 提供，见 [候选模型使用说明](../SystemCode/models/vad/candidates/README.md)。组员可直接加载做推理或继续训练，不必另等原 `.pt` 文件。完整训练驱动、数据和逐轮记录仍不在 Git 中；复现原训练时需以下本地研究材料，保持同样的仓库相对路径：

- `SystemCode/experiments/vad/train_local_v2.py`：固定特征、数据读取、训练与评分逻辑。
- `SystemCode/experiments/vad/compare_context.py`：TCN/CRNN 结构与CPU实验入口。
- `SystemCode/experiments/vad/report_context.py`：检查点复核与报告逻辑。
- `Dataset/local-research/vad/context-tcn/`、`context-crnn/`、`neural-v2/` 的 config/result/检查点，作为基准；可不传其它中间检查点。
- A 已冻结的共享数据清单、train/dev标准音频和reference，按 `SystemCode/data/README.md` 校验。不要只拷贝音频而遗漏索引/来源哈希。

C 共享时为文件生成 SHA256 清单；GPU 组员接收后逐项复核并记录仓库提交。当前脚本明确使用 CPU，**不能仅安装 CUDA 后直接声称 GPU 训练**。第3节的适配是开跑前的必要工作，可由 GPU 组员或其 coding agent 完成。

## 2. 独立 GPU 环境

建议 Linux x86_64；Windows 可用，须单独记录版本。采用 Python3.11 独立虚拟环境，不覆盖项目后端环境。

RTX5090 属于 Blackwell；使用支持其架构的 CUDA 构建，避免旧 cu121/cu126 构建。官方提供 PyTorch2.10.0 的 cu128 wheel，可与 C 当前 PyTorch主版本保持一致。依据：[PyTorch官方安装历史](https://pytorch.org/get-started/previous-versions/)、[PyTorch官方论坛的5090支持说明](https://discuss.pytorch.org/t/pytorch-support-for-nvidia-rtx-5090/221612)。驱动须兼容该运行时，安装前检查 NVIDIA 官方驱动说明；不能仅以 `nvidia-smi` 的 CUDA 显示值判断 PyTorch 可用。

以下命令从仓库根执行：

```bash
python -m venv .venv-vad-gpu
```

Linux：`source .venv-vad-gpu/bin/activate`；Windows PowerShell：`.\.venv-vad-gpu\Scripts\Activate.ps1`。

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pip install torch==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip check
nvidia-smi
```

本实验不需要 torchvision/torchaudio。把下列代码保存到本地研究目录并运行，先验证实际 GPU 反向传播，而不只检查 is_available：

```python
import torch
assert torch.cuda.is_available(), 'CUDA unavailable'
print(torch.__version__, torch.version.cuda)
print(torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))
print(torch.cuda.get_arch_list())
m = torch.nn.Conv1d(40, 24, 3, padding=1).cuda()
x = torch.randn(4, 40, 512, device='cuda')
m(x).square().mean().backward()
torch.cuda.synchronize()
assert all(torch.isfinite(p.grad).all() for p in m.parameters())
print('GPU convolution forward/backward passed')
```

失败先排查驱动、wheel及虚拟环境，不静默回退 CPU。成功后保存 `pip freeze`、操作系统、GPU型号、驱动、CUDA/cuDNN与PyTorch版本。

## 3. GPU 训练入口的必要适配

另建 ignored `SystemCode/experiments/vad/train_gpu.py`，复用现有特征/标签/评分，不修改生产运行器。实现并校验这些参数：model、seed、epochs、device、batch-size、width、dilations、augmentation、output。当前该文件尚未实现，以下是实现要求，不是可立即执行的现有命令。

1. 模型、输入、标签、mask和BCE的pos_weight全部放在相同device；评估回传 NumPy 前使用 `detach().cpu()`。随机种子覆盖 Python/NumPy/Torch/CUDA。
2. FP32作为第一阶段基准；固定TF32设置、关闭cuDNN benchmark。启用确定性模式，必要时启动前设置 `CUBLAS_WORKSPACE_CONFIG=:4096:8`；不支持的操作应明确记录，不悄悄忽略确定性错误。跨CPU/GPU不要求逐位一致。
3. TCN 根据 dilation 计算 halo（3点卷积时为 dilation之和），训练与验证不混淆真实帧/padding；CRNN 每512帧重置状态，与原实验一致。
4. 每个run写入独立目录，拒绝覆盖旧实验；保存完整配置、数据manifest哈希、脚本哈希、环境、每epoch损失和全部阈值指标。
5. checkpoint 保存CPU state_dict、train-only mean/std、模型结构、seed、阈值、最佳epoch和哈希，便于 C 在CPU复核；若支持中断续训，再保存优化器与随机状态。
6. 计时前后 `torch.cuda.synchronize()`；报告特征准备、训练、验证、推理分别耗时，记录峰值 allocated/reserved显存。首轮num_workers=0，避免Windows多进程差异；后续吞吐优化单独记录。
7. BF16仅作可选速度实验，确认支持后使用autocast；不把精度模式变化混入结构对照。暂不使用FP8、torch.compile或多GPU。

先用小批次检查输出形状、loss/梯度有限和padding mask，再加载旧TCN checkpoint，核对CPU/GPU预测的最大误差及阈值翻转帧数；差异须解释，不能直接套用旧结果。

## 4. 固定数据与实验矩阵

train：ES2002/ES2005各a–d；dev：ES2011a–d。test ES2004继续封存，禁止查看或参与阈值/结构选择。不能随机拆帧造成同场会议泄漏。

共同保持40维log-Mel、20ms非重叠帧、仅train标准化、512帧训练块、batch32、Adam lr0.001、原加权BCE、原阈值网格。参考标签来自lexical transcriber segment并集，含段内停顿，不能宣称精确音素边界。

| 阶段 | 实验 | 数量与预算 | 要回答的问题 |
| --- | --- | --- | --- |
| G0 环境与复现 | 原Tiny CNN、TCN24、CRNN24 | 各1次，seed20261024，6 epochs，FP32 | GPU版本能否复现既有趋势；不能要求精确同分 |
| G1 稳定性，最高优先 | 同上3种网络 | seeds20261024/25/26，各6 epochs；复用G0共9次 | TCN的提升是否跨seed稳定 |
| G2 容量消融 | TCN48和TCN96；固定dilations1/2/4/8/16 | 各3seed，每次6 epochs，共6次 | 增加通道是否改善；是否只是过拟合 |
| G3 训练长度与增强 | G1/G2按均值选出的结构：无增强 vs 增强 | 两组各3seed，各最多30 epochs，共6次 | 长训练、增强分别是否有收益 |
| G4 可选上下文消融 | 当前优选宽度，dilations1/2/4/8/16/32，与原长度对照 | 两组各3seed，6 epochs，共6次 | 增大上下文是否提升；必须同预算重跑对照 |

G3 两组使用相同早停策略：最少6 epochs，之后dev最优F1连续5轮无提升停止，最多30；保留最佳checkpoint。G0–G2固定6轮，不提前停。G4只有时间充足且G1完成才运行，不增加Transformer大范围搜索。

G3增强作为一组预先固定的候选：训练波形以0.5概率加均匀[-6,+6]dB增益、独立0.5概率加15–30dB SNR的合成白噪声；用训练块功率标定噪声、全零块不按零功率计算SNR，明确跳过噪声并记录。波形保持float，记录越过[-1,1]的比例，不隐式剪裁；重新计算相同log-Mel，仍用原train-only统计量。验证完全不增强。不得从dev/test截取噪声。该增强不是远场真实噪声的充分模拟；若有效，再单独拆开增益/噪声做消融。

## 5. 如何选择与停止

单run：按dev micro F1、Recall、较低阈值排序，相同则较早epoch。模型组：报告3seed均值、样本标准差、每seed和每场结果，不只挑最好seed。先按均值F1排序；差距小于0.3个百分点视作工程上近似，优先召回更高且CPU推理更轻的候选。这是预设决策规则，不是显著性检验。

保存Precision/Recall/F1、TP/FP/FN/TN、每场指标、参数量、CPU推理耗时、GPU峰值显存及失败记录。另在dev参考语音区间按时长分组（≤0.5秒、0.5–1秒、>1秒）报告语音帧召回和样本数；此处的“短段”不等于已人工验证的短回复。

纯数字静音（10秒及跨块长度）、尾帧、长静音后语音、分块边界都需回归；任何语音区间不得越界或重置时间。增强后F1升但短段召回下降必须报告。测试集仅在团队冻结模型/阈值后统一评估一次；不能看test后回头调参。

## 6. GPU时间和显存安排

第一轮仅预约30分钟完成环境检查和G0实测；安装/传数据可能额外耗时，不保证30分钟内完成。先用batch32测峰值，不凭32GB标称显存推断能跑任意配置。OOM保留失败日志，成组调整batch并标记为新设置，不能只给某个模型换batch仍称严格对照。

初始建议总计算预算2小时（不含下载/安装）：先完成G1，再G2/G3，G4可省略。按G0实际的每epoch和dev评分时间估计后续预算：所有run预计epoch数×实测每epoch耗时，加特征准备/验证/保存开销；给30%余量。这是排期上限，不是已测5090耗时。GPU利用率低时先检查CPU特征和数据加载，别为占满显卡盲目扩大模型。

## 7. 请回传给 C 的材料

每个run放 `Dataset/local-research/vad/gpu-5090/<run_id>/`：

```text
config.json             # 所有设置、split、manifest/脚本哈希
metrics.jsonl           # 每epoch训练损失与完整dev阈值评估
result.json             # 最佳epoch/阈值、累计与逐会议计数
best.pt                 # CPU可加载的权重和标准化统计
verification.json       # 静音、边界、CPU/GPU差异、短段召回
runtime.json            # 环境、GPU/CPU耗时和峰值显存
stdout.log              # 包含失败原因，不删失败run
SHA256SUMS              # 交付文件的校验清单
```

再附 `comparison.csv`（每run一行）与 `README.md`（实际命令、复现步骤、未完成项、结论）。目录中不要放密钥或原始录音副本。实验包通过团队约定的文件渠道交付，不把权重和逐轮实验推到GitHub；本计划可以进入仓库协作资料。

C 收到后重新加载权重并重算dev，验证CPU部署成本，再实现候选运行器与版本锁；A/B做真实ASR/说话人联调。不要覆盖现有 `runtime.npz` 或修改 `model.lock.json`。本次仅交付训练计划，尚未访问组员机器、传输数据或运行任何5090任务。
