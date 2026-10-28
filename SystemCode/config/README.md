# 共享配置 v1.0.0（独立 health 契约 1.2.0）

[project.example.json](project.example.json)是经过 `meettrace_contracts.config.load_config` 校验的首版公共配置；不是服务已支持媒体处理的声明。工程默认冻结上传 WAV/FLAC/MP3/M4A、1–2通道、8–96kHz、最长3600秒/200MiB，内部标准为16kHz mono PCM16 WAV；第5步已用固定PyAV/NumPy实现真实解码，不需要系统FFmpeg CLI。

API 前缀 `/api/v1`，时间为原录音秒数与半开区间；契约/结果 schema 版本为1.0.0。第6步冻结AMI Scenario-only开发子集、Array1-01单远场通道及SystemCode/data/ami.selected.json路径；见[数据说明](../data/README.md)。配置仅填入原有Data字段的值，19公共schema形状不变。公共配置中的聚类阈值和摘要API型号保留null；实际模型由各自冻结lock约束，摘要运行配置独立提供，不由null覆盖。

[contracts.schema.json](contracts.schema.json)提供结构 schema；独立 HealthResponse 1.2.0 将 processing_ready 改为严格布尔值，表示转写处理就绪，摘要能力单独报告。既有1.0.0结果类型保持结构不变。[contract.examples.json](contract.examples.json)提供机器可识别的模拟结果。生成方法见[后端 README](../backend/README.md)，字段/跨对象校验范围见[API 契约](../../Miscellaneous/API_CONTRACT.md)。Python 校验是权威，JSON Schema 不能替代引用/版本/成对时间校验。

A 维护公共配置；B/C 提供模块配置。模型和摘要默认关闭，分别显式开启；摘要 `SummaryServiceConfig` 仅保存 endpoint/model/reasoning/预算，不保存密钥。
API key 只由服务器环境提供，不写配置文件或 CLI/数据库/日志；不自动读取 `.env`。
`MEETTRACE_SUMMARY_ENDPOINT`、`MEETTRACE_SUMMARY_MODEL` 无代码默认值；OpenAI 示例为完整 Chat Completions endpoint、`gpt-6-luna` 和显式 reasoning `none`。
摘要默认120秒/每块2次/2500总生成 tokens/12000字节/32块，配置就绪不代表已验证 provider；预算不是费用保证。
环境变量、边界、摘要-only HTTP 和联合模式见[后端说明](../backend/README.md#显式真实摘要与语音模型独立)及[摘要说明](../backend/meettrace_backend/summary/README.md)。

A 推理发布来源由 `inference-release.json` 单独固定，不改变公共配置契约。当前公开仓库为 [Mizhiwu306/prs-meettrace-whisper-medium](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium)，revision `d287824cdc743418f36a47d96e4025202950f644`；manifest为26383字节，SHA-256 `dcd108a7febd018c307b4939a590f3214b0609ebd72caa37bb74719c43e59bec`。不以浮动 main/tag 替换 pin。上传、匿名远端文件核验及完整冷下载/随后离线本地复用已验证；20份资产hash与源包一致。短音频真实GPU ASR+CTC已通过，模型/策略hash未变，不据此宣称准确率提升。操作前须取得包含下载实现与匹配发布配置的代码版本，旧 checkout 未必支持；获取条件及离线行为见[inference说明](../models/inference/README.md)。
