# 共享配置 v1.0.0（新增health契约1.1.0）

[project.example.json](project.example.json)是经过 `meettrace_contracts.config.load_config` 校验的首版公共配置；不是服务已支持媒体处理的声明。工程默认冻结上传 WAV/FLAC/MP3/M4A、1–2通道、8–96kHz、最长3600秒/200MiB，内部标准为16kHz mono PCM16 WAV；第5步已用固定PyAV/NumPy实现真实解码，不需要系统FFmpeg CLI。

API 前缀 `/api/v1`，时间为原录音秒数与半开区间；契约/结果 schema 版本为1.0.0。第6步冻结AMI Scenario-only开发子集、Array1-01单远场通道及SystemCode/data/ami.selected.json路径；见[数据说明](../data/README.md)。配置仅填入原有Data字段的值，19公共schema形状不变。聚类阈值和摘要API型号仍为null，等待对应任务。

[contracts.schema.json](contracts.schema.json)提供结构 schema（第2步追加独立HealthResponse1.1.0，原1.0.0类型保持结构不变），[contract.examples.json](contract.examples.json)提供机器可识别的模拟结果。生成方法见[后端 README](../backend/README.md)，字段/跨对象校验范围见[API 契约](../../Miscellaneous/API_CONTRACT.md)。Python 校验是权威，JSON Schema 不能替代引用/版本/成对时间校验。

A 维护公共配置；B/C 提供后续模块配置。真实凭据只存在环境变量或被忽略的 .env；运行设置仅配置文件路径和日志级别，见后端脱敏.env.example；不自动读取.env、不调用外部摘要服务。
