# 共享配置

[project.example.json](project.example.json)记录模型分工、英文录音范围、原录音时间轴及摘要来源要求。`null` 表示待确定的技术选项，不等于零或默认允许。

A 维护公共配置，B/C 提供模块增量。真实密钥放在本地环境变量或被忽略的 `.env` 中。首次实现同步增加配置加载、数据验证和脱敏 `.env.example`。
