# C：VAD 改进方向与实验安排

更新：2026-10-25。此前只训练了一种 Tiny CNN 架构；v1/v2 是阈值搜索轮次。能量阈值是非神经网络基线。

## 检索与选择

| 方向 | 依据 | 本项目安排 |
| --- | --- | --- |
| 更长时间上下文、残差卷积 | [Wang 等，Interspeech 2023](https://www.isca-archive.org/interspeech_2023/wang23k_interspeech.html)研究卷积编码与残差解码 VAD | 首轮训练轻量膨胀残差 TCN，63帧上下文；借鉴方向，不声称复现论文 |
| 卷积结合循环记忆 | [Gudepu 等，Interspeech 2023](https://www.isca-archive.org/interspeech_2023/gudepu23_interspeech.html)研究利用长上下文的动态 RNN | 首轮训练 CNN+GRU；不是论文 DE-RNN 的复现 |
| 外部预训练参照 | [Silero 官方项目](https://github.com/snakers4/silero-vad)提供预训练 VAD | 后续可做独立外部基线，不代替自主训练；本轮不引入其权重 |

这些方向可能改善短上下文下的误判，但论文结果不能直接当成本项目提升。

## 首轮对照原则

保留已有能量与 Tiny CNN；新增 TCN、CNN+GRU。共同使用原40维log-Mel、20ms帧、train-only标准化、6轮训练、相同seed/优化器/损失/阈值网格。TCN扩大感受野，CNN+GRU增加循环状态；两者参数量不同，需要报告，不能把所有变化归因于结构本身。

train 固定 ES2002/ES2005、dev 固定 ES2011（各a–d），不读取 test ES2004。按 dev micro F1、Recall、较低阈值选择，报告全部4场dev。单seed、单dev系列仅能支持探索性判断；后续需多seed和下游验证。

进一步的增益/噪声增强、平滑与边界扩展作为单独消融，不和首轮结构变化混在一起。若需要保护短回复，应共同观察召回和下游ASR，不只追求F1。

## 交付与接入门槛

实验方案细节、代码、训练日志、检查点和逐轮结果按仓库规则留在本地 `Dataset/local-research/vad/` 与 `SystemCode/experiments/vad/`；本文件只维护方向与协作约定。结果另交本地实验报告，不写最终项目报告。

新候选必须完成静音、分块一致性、时间轴和推理资源验证，再由C提供运行适配、锁定权重与版本，A/B进行下游联调。当前已经交接的CNN运行服务与model.lock保持不变；不要直接把实验checkpoint装进已有NumPy运行器。
