# MeetTrace 项目范围

## 核心流程

上传英文会议录音，识别语音区间、转写文字和说话人，合并带时间戳的转写，生成包含证据链接的摘要、决定和行动项。用户可筛选 Speaker、回听原录音并导出结果。

| 模块 | 负责人 | 目标 |
| --- | --- | --- |
| Whisper small | A | 微调并比较 WER |
| ECAPA-TDNN | B | 微调、聚类并评估 DER 和人数 |
| 轻量 VAD | C | 训练并与能量基线比较 Precision/Recall/F1 |
| 公共后端与对齐 | A | 一套 FastAPI、SQLite、原录音时间和版本管理 |
| 最终转写合并 | B | 词时间与说话人区间匹配，保留不确定标记 |
| 网页与摘要 | C | React、外部 LLM API、来源检查、回听和导出 |

## 范围边界

首版处理上传录音，使用录音内匿名 Speaker 标签。实时会议接入、跨会议身份识别、真实姓名识别和重叠语音独立音轨恢复属于后续扩展。数据采用AMI Scenario-only开发子集，train ES2002/ES2005、dev ES2011、test ES2004各a/b/c/d；统一Array1-01单远场通道，见[数据说明](../SystemCode/data/README.md)。

摘要必须引用当前转写的片段；未知负责人或期限保留为空。模型、VAD 阈值和聚类设置由验证集选择，测试集用于最终评估。

## 当前阶段

2026-10-14 已建立项目目录与 CI；A 第1步已冻结公共配置、DTO/schema、HTTP设计和模拟样例，提供离线验证。第2步已建立单一FastAPI基础服务，实际支持health、文档和OpenAPI；第3步已实现SQLite/文件存储及内部结果版本保存，health真实核验数据库；会议处理能力仍未实现。第4步已提供HTTP上传/常用查询与有条件原录音读取；第5步已实现真实解码/标准化及专用runner，成功保持queued/vad，失败记录audio阶段错误；第6步已真实准备16场AMI房间录音及共享标注/index，第7步已增加内部服务契约、显式编排/版本和模拟CLI，第8步独立Whisper/native开发基线、第9步独立CTC词对齐已实现；首轮独立Whisper微调已完成3epoch/198updates、完整4dev最优epoch1 WER30.0305%，最佳权重与Robust全局对齐独立对照也已完成，完整HTTP模型生命周期仍未实现。应用、数据准备、三个模型训练和模型效果评估按[实施计划](IMPLEMENTATION_PLAN.md)推进。

## 待确定技术选项

上传WAV/FLAC/MP3/M4A、1–2通道、8–96kHz、3600秒/200MiB，内部16kHz mono及原录音秒时间轴已作为工程默认冻结；实际解码支持按音频步骤实现。API与结果schema版本为1.0.0，详见[公共契约](API_CONTRACT.md)。AMI子集及房间麦克风已冻结；第9步独立对齐固定预训练Wav2Vec2/CTC，公共配置形状保持；VAD网络/特征、聚类阈值和摘要API型号仍待后续任务确定，配置中的 null 保留待定含义。

## A 第8步：独立预训练ASR基线

SystemCode/models/asr提供固定Whisper small的显式下载/完整性校验、离线整段推理和完整四场dev WER入口，以及第7步Recognition适配器（无词时间）。真实测量与范围见该模块README和SystemCode/experiments/whisper-small-dev-baseline.md。当前预训练基线保留；独立微调实测见首轮试验说明，尚未完整HTTP模型生命周期集成；health.processing_ready=false、模型状态和普通HTTP queued/vad不变。

## A 第9步：独立词级时间对齐

SystemCode/models/alignment提供固定英语预训练Wav2Vec2 CTC依赖的获取/校验、原音频+Recognition对齐服务与独立CLI。全局强制路径经冻结posterior/时长门槛产生候选词时间，失败双null；保持ID/文字/顺序/ASR版本，不恢复遗漏词。复用38.0598% WER native协议的冻结dev预测；对齐不会改善WER。模型许可、精确样本偏移、资源边界和开发验证见模块README。未接真实VAD/speaker/merge/LLM或HTTP模型生命周期，公共schema/config形状保持。

## 首轮Whisper微调实现范围

独立监督训练/安全checkpoint与resume、native同协议dev评估和显式模型身份实现见[试验说明](../SystemCode/experiments/whisper-finetune-v1.md)。固定train ES2002/ES2005、dev ES2011，test ES2004不触碰；保留checkpoint0，不预设效果提升。已完成3epoch/198updates，4dev最优epoch1 WER30.0305%（基线38.0598%）；后两轮未改善，test未使用，HTTP仍未集成。

## 最佳Whisper权重与固定Robust全局对照

四场dev/212窗真实ASR重跑及fresh Robust全场概率/原native精确控制已完成，执行与后置诊断全程clean freeze1da86ae；test未使用。WER38.0598%→30.0305%，候选7658/13307（57.5487%）→8195/16135（50.7902%），source-disjoint19→2。自动参考尾部减少但仍存在，coverage不是时间准确率，默认服务与门槛保持。见[报告](../SystemCode/experiments/ft-native-robust-global-v1.md)。

## A integration前独立推理交接

显式候选v1已完成独立bundle导出、CPU完整tensor预检、通用CLI与AsrService/AlignmentService装配、资源/取消和B/C接口说明。clean freeze3e3bbce完成整场generic输入及无Git/无experiments/旧Dataset隔离便携真实验收，模型与固定CTC结果精确复现，仍保留低候选比例与2来源异常。751本地测试通过/2skip，16份主审验收与失败证据已归档。生产只需相容执行代码+完整包，不依赖旧训练run、dev索引或Git HEAD。见[A交接报告](../ProjectReport/A_PREINTEGRATION.md)。B/C真实模型、HTTP生命周期/任务队列、前端/LLM/retry/export及端到端联调仍待integration，普通HTTP/default/公共19资产不改。

## A 固定路径门槛对照

独立CPU门槛实验已在clean freeze f203f11完成9预注册臂/4dev盲mask与后置诊断，文本、CTC路径/raw时间及非score门槛固定。最宽候选8195/16135→9955/16135（61.6982%），新增global配对中点>1/>2秒14/5、终点43/11，unknown351；候选率不是准确率，working单例不构成改默认依据。原passed时间和2来源异常不变，未GPU/训练/碰test；184旧资产不变。792测试通过/2skip与主审路径/mask/全诊断及52PCM独立复验完成，见[报告](../SystemCode/experiments/threshold-ablation-v1.md)。下一步人工校准或ASR协议/更强模型/新训练数据对照须另行授权，本轮不切默认或实现HTTP集成。
