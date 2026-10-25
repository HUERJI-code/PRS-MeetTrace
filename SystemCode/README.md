# MeetTrace 系统代码

已发布默认是整段 ASR/CTC；A turn/segment 候选仅有本地实现，本次仅发布说明，普通克隆不含候选运行代码。 参见[处理路线、调用前提与验证边界](../Miscellaneous/A_PROCESSING_ROUTES.md)。

本目录为 A/B/C 共同开发入口。已实现的服务与模型入口分别提供运行命令、依赖和回归测试；完整 HTTP 模型流程仍待 integration。

| 目录 | 用途 | 负责人 |
| --- | --- | --- |
| [config](config/README.md) | 共享配置与参数 | A 汇总 |
| [data](data/README.md) | 数据准备与清单 | A 维护划分，三人准备各自模型样本 |
| [backend](backend/README.md) | FastAPI、存储和流程 | A 搭建，B/C 接入所属服务 |
| [frontend](frontend/README.md) | React 页面 | B（2026-10-21 起） |
| [models/asr](models/asr/README.md) | Whisper | A |
| [models/alignment](models/alignment/README.md) | 固定预训练CTC词级对齐依赖 | A |
| [models/speaker](models/speaker/README.md) | ECAPA-TDNN | B |
| [models/vad](models/vad/README.md) | VAD | C |
| [models/inference](models/inference/README.md) | 独立模型包、ASR/对齐服务与 CLI | A |
| [tests](tests/README.md) | Python 业务测试 | 各自负责 |


准确度研究代码与逐轮记录只保留本地，不提交 GitHub。仓库保留项目运行/集成代码、回归测试和必要说明；integration 后再整理最终报告。
