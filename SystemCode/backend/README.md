# 共用后端：公共契约阶段

A 第1步已提供 `meettrace_contracts` 公共 Pydantic 模型、配置加载、引用/版本检查和可重现 schema/模拟样例。尚未建立 FastAPI 服务、SQLite、上传处理、解码或推理管道；当前没有启动命令和在线接口。

B 导入 WordTimeline、SpeakerTimeline、TranscriptResult；C 导入 SpeechIntervals、SummaryResult、ProcessingStatus、ExportResult。所有录音时间都使用原始时间轴；摘要执行 `validate_summary(transcript, summary)`，导出执行 `validate_export`；MeetingDetail/ExportDocument 会检查组合对象。结构校验不判断摘要文字是否被证据支持。

从仓库根目录执行（Python 3.11 为 CI 基线）：

```bash
python -m venv .venv
# Activate the project-local environment using your platform's activation script.
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests -q
```

重新生成已提交的 schema/模拟样例：

```bash
# Set PYTHONPATH=SystemCode/backend in the current shell.
python -m meettrace_contracts.schema
python -m meettrace_contracts.examples
```

测试是离线校验，不下载模型/音频、不调用摘要 API。Windows 如系统临时目录不可访问，可把 TEMP/TMP 指向自己的可写临时目录再运行测试。业务模块与环境变量在下一步骤实现，不为未实现服务提供虚假的 .env 或运行方法。

API 请求/响应与错误设计见[契约](../../Miscellaneous/API_CONTRACT.md)，固定默认值见[配置说明](../config/README.md)。JSON Schema 没有 Python 跨字段/对象验证，应同时使用公共校验入口。公共模型仅包含结构与一致性验证；服务函数、数据库和任务锁按后续步骤实现。
