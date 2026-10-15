# A：integration前推理交接验收

2026-10-15。显式候选v1已完成独立模型包、通用CLI、可调用服务装配、资源生命周期和B/C交接说明。它装配已选epoch1/update66 Whisper与固定Robust全局CTC，未接入普通HTTP或替换默认服务。安装、完整20文件清单政策、命令、Services装配及原创合成样例见[模块说明](../SystemCode/models/inference/README.md)；数值与文件SHA见[脱敏摘要](A_PREINTEGRATION.summary.json)。音频、真实文字、字符路径、模型和完整运行证据只保留在ignored Dataset。

## 候选与证据身份

最终执行freeze为`3e3bbceb05ae793e9c6086e95c95fe31412cd444`，47执行文件的磁盘字节与Git blob逐SHA一致，source identity为`0e647f2bb0358d8e7a0c938ed39b8d120139250fb2e9ceba99aeede06ed697ea`。生产兼容检查使用source与政策，不把此Git HEAD当正常推理先决条件；文档提交、合并main及无Git分发均可运行。

正式模型包位于`Dataset/bundles/a-preintegration-candidate-v2-retry1`，manifest SHA为`9a2dd5ab47475465fcef581d02fd522dd54146e579bebd8745dc840d90a433e3`，bundle identity为`fb5c63b4568bcc5bcdbfd6c900f385198d0841de0456f8c3f1d7a584fb457a2d`。ASR身份保持`whisper-small-ft-native-e7c728a8c927b99fae919b488c4bd926`，独立alignment身份为`robust-global-candidate-v1-7cf0d07d1f7cceeecc80cb9e31bb3cf1`。模型权重、原native生成政策、Robust官方配置和所有CTC门槛保持。

20资产与原始来源逐SHA/bytes一致；479个ASR和424个Robust tensor的名字、shape、dtype及全部有限性通过CPU检查。导出后的运行不需要训练目录、AMI索引、历史预测或缓存。主审复制代码与bundle到无Git、无整个experiments目录的隔离位置，封锁原Dataset和网络；CPU预检实际未导入Torch、Transformers及五个历史实验namespace，真实GPU推理也只使用新输入和独立包。

## 正常推理与控制

整场ES2011a仅作为预声明验收音频，正常CLI传显式PCM及generic meeting ID，不输入参考、dev索引或旧预测。完整预测成功发布后才作旧结果控制。1800秒协作deadline下，1113.845375秒音频运行87.979935秒，38个ASR窗与43个Robust声学窗全部完成。该耗时是本机单次观测，不作跨硬件或端到端性能保证。

| 验收输入 | 原始词数 | 候选词数 | normalized字符 | 全局声学帧 |
| --- | ---: | ---: | ---: | ---: |
| whole-a | 2790 | 968 | 10585 | 55692 |
| source-a8 | 12 | 1 | 57 | 1499 |
| source-d59 | 61 | 30 | 232 | 1499 |
| short-tail-d66 | 2 | 0 | 8 | 116 |

整场ASR整个prediction除耗时外与旧epoch1逐语义精确相等，包括raw generation/native segments。fresh `log_probs` float32及centers float64逐数组精确复现旧固定Robust控制；公开词结果仅generic meeting/alignment identity不同。主审独立重放全部Viterbi、资源预算、逐字符posterior/peak/occupancy/internal blank和公开双null门槛，整场及三个便携病例全部通过。三个短窗使用相同PCM另做旧Robust控制，未把裁窗结果冒充整场对齐。

整场仍保留来源窗异常`asr-000665`（source13，1.19753125秒）及`asr-001746`（source25，10.10246875秒）。短窗0来源异常只是裁窗边界验收，不能据此称异常改善。2790词中1822词未获候选时间；短尾2词均失败双null。低候选率、未知时间和不确定性均保留。

候选选择依据仍是[先前完整4dev对照](../SystemCode/experiments/ft-native-robust-global-v1.md)：WER38.0598%→30.0305%，但候选比例57.5487%→50.7902%，仍有2来源异常及自动参考长尾26.85/18.29秒，最差会议WER退化。本次验证证明独立装配的精确复现与可运行性，不新增准确率结论；候选覆盖不是时间准确率，自动参考不是gold，未主观听音、未训练、未访问test、未调门槛。

## 资源、失败与取消

真实设备RTX5090/CUDA12.8，Torch2.10.0+cu128、Transformers4.57.6。Whisper FP16/eager、Robust F32/eager/eval、deterministic与TF32off实测；全部strict loading列表为空，真实English/transcribe前缀为50258/50259/50359/50257。整场ASR峰值allocated714122240/reserved763363328 bytes；Robust为1892863488/2466250752 bytes。

每阶段释放后allocated34603008（33MiB）/reserved35651584（34MiB），与主审独立无模型operator暖机context baseline精确一致。便携三个病例实际模型weakref全部None；不宣称CUDA context或全局算子驻留消失，也不推断后端内部实现。

主审真实decoder第一次forward后触发Cancelled，并故意在GPU `.to`后制造partial-load失败。保留调用方异常对象时，两者均无原cause/context和模型activation链、所有模型weakref为None、lease已释放、live allocated回到同一暖机baseline；安全stage/cause_type和两项资源指标保留。协作取消在安全边界响应，不能硬中断正在执行的kernel/加载/hash。共享lease仅约束使用同部署锁目录的协作进程；跨checkout须显式共享目录，不能阻止任意外部CUDA程序。

初次freeze1df9235的整场调用在加载模型前失败：CUDA context未初始化即reset peak stats。修复为init→set_device→reset→load，另补构造半失败的安全资源证据；新freeze与新bundle重新验收，未放宽strict loading或门槛。受限Windows sandbox另发生export/atomic publication PermissionError，失败目录原样保留、无成功manifest；必要文件权限下使用全新目录成功重跑，不覆盖或将失败冒称成功。主审便携首次a8发布也遇同类权限错误，fresh重跑通过。

## 测试与交接边界

本地完整751通过/2项Windows权限skip/2warning，61项新增原创离线测试覆盖实际CTC与adapter、坏包/PCM、短尾/空识别/部分失败、预算/精确输出字节、跨进程lease、协作取消、trace弱引用、半加载释放、source漂移及成功最后发布。47基础设施测试、仓库checker与pip check通过。CI仅metadata依赖，不安装Torch/GPU。主审16份独立proof的文件hash与index hash保留在脱敏摘要，94历史执行/公共资产不变。

B/C接收既有Recognition/WordTimeline契约，保留原word ID、文字、顺序、ASR版本和原音频秒轴；failed两时间为null，speaker/归属继续允许unknown与needs_review。CLI的空SpeechIntervals仅whole-audio适配placeholder，不能当真实VAD“无语音”。默认独立deadline1800秒不延长调用方既有120秒Context；3600秒输入上限不保证通过8e9 DP预算。合成正常/unsupported/未知时间例均为原创，无真实文字。

五项本阶段交付已完成；integration仍需B/C真实VAD/speaker/merge、任务队列及模型生命周期/超时设计、HTTP runner装配、ready/health、持久化与失败恢复、前端未知时间展示，以及真实LLM/summary retry/export和端到端验收。普通HTTP仍queued/vad、processing_ready=false。本次未给B/C发送消息，也未实现其模型或上述生命周期。
