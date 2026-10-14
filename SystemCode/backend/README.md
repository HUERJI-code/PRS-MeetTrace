# 共用后端

A 建立一套 FastAPI 服务、SQLite、文件存储、配置、状态查询和处理流程；B 接入说话人分析与转写合并，C 接入 VAD、摘要和导出。

拟采用 `app/audio/`、`app/alignment/`、`app/meetings/`、`app/pipeline/`、`app/vad/`、`app/diarization/`、`app/transcript/`、`app/summary/` 和 `app/exports/`。当前这些业务模块尚未实现。

第一批 Python 代码同时提交 `requirements-ci.txt` 与实际 pytest 测试。安装应支持从仓库根目录运行：

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests -q
```

实现时再补充启动命令和环境变量；参考[接口草案](../../Miscellaneous/API_CONTRACT.md)。
