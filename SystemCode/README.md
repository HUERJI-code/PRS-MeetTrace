# MeetTrace 系统代码

本目录为 A/B/C 共同开发入口。当前只有目录、配置和模块约定；首次实现同时提供可运行命令、依赖和测试。

| 目录 | 用途 | 负责人 |
| --- | --- | --- |
| [config](config/README.md) | 共享配置与参数 | A 汇总 |
| [data](data/README.md) | 数据准备与清单 | A 维护划分，三人准备各自模型样本 |
| [backend](backend/README.md) | FastAPI、存储和流程 | A 搭建，B/C 接入所属服务 |
| [frontend](frontend/README.md) | React 页面 | C |
| [models/asr](models/asr/README.md) | Whisper | A |
| [models/speaker](models/speaker/README.md) | ECAPA-TDNN | B |
| [models/vad](models/vad/README.md) | VAD | C |
| [experiments](experiments/README.md) | 固定划分上的评估 | 各自负责 |
| [tests](tests/README.md) | Python 业务测试 | 各自负责 |
