# 可复现实验

A 负责 WER、对齐和系统耗时；B 负责 DER、人数及词级归属；C 负责 VAD、摘要人工评估和界面流程。

每次实验记录会议清单、音频通道、数据与模型版本、参数、评分规则、设备、代码提交和原始结果。实际运行产物放在本地 `Dataset/runs/`，报告用的小型汇总表与图按需提交。

模型选择在验证集完成。普通 PR CI 不运行全量训练、下载 AMI 或调用付费摘要服务。

A第9步固定CTC对齐服务与完整native-ASR开发集词时间候选记录见[实验报告](ctc-word-alignment-dev.md)及[脱敏数字/hash](ctc-word-alignment-dev.summary.json)。原字词保持，failed双null；候选覆盖率不是边界准确率，WER不变。

固定ASR原30秒来源窗的A/B对照见[对照报告](ctc-source-window-comparison.md)及[脱敏汇总](ctc-source-window-comparison.summary.json)。未支持提高候选覆盖率的假设，默认v1保持；匹配参考长尾与共同/新增/丢失分组需同时解读。

首轮独立Whisper微调已完成3epoch/198updates，4dev最优epoch1 WER30.0305%（native基线38.0598%，test未使用）；受控运行、train/dev/test隔离与安全resume见[试验说明](whisper-finetune-v1.md)。HTTP模型生命周期未接入。

## 最佳FT上游权重与Robust全局CTC

首轮最佳Whisper权重已真实重跑四场dev，再以不变Robust fullaudio/global CTC及质量门槛对照原native文字；受控阶段及复现HEAD限制见[meettrace_ft_alignment](meettrace_ft_alignment/README.md)。WER38.0598%→30.0305%，候选7658/13307→8195/16135、比例57.5487%→50.7902%，来源窗异常19→2；仍有自动参考长尾，不能称全面改善。见[完整报告](ft-native-robust-global-v1.md)及[脱敏数字/hash](ft-native-robust-global-v1.summary.json)。
