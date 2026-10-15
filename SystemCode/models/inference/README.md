# A pre-integration显式推理候选v1

本模块装配已选epoch1/update66 Whisper与固定Robust全局CTC，供integration前交接；不注册普通HTTP、不替换旧默认ASR/alignment、不修改19公共schema。候选不是正式端到端服务。代码与61项原创离线测试、独立模型包、CPU预检和分阶段真实GPU验收已完成；完整751通过/2skip，16份主审验收与失败证据已归档。正式执行freeze为3e3bbce，生产按source/政策兼容，不要求该Git HEAD。详见[A报告](../../../ProjectReport/A_PREINTEGRATION.md)及[脱敏数值/hash](../../../ProjectReport/A_PREINTEGRATION.summary.json)。

## 候选与不确定性

ASR保留`whisper-small-ft-native-e7c728a8c927b99fae919b488c4bd926`，权重SHA `4d2079013bf3f41bea2bb296b73552fd2c093bc5f3e71a8a8c5be23037939bc0`。使用原native timestamp/seek、30秒外窗、English/transcribe、FP16/eager；粗segment不是词时间。对齐固定Robust-Libri revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`、权重SHA `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`，F32 CUDA/eager/官方all-one mask，复用原全局CTC和全部posterior/时长/blank门槛。独立alignment版本由bundle、政策及执行source共同计算，不冒充旧实验版本。

候选方案保留[既有负面结果](../../experiments/ft-native-robust-global-v1.md)：WER38.0598%→30.0305%，但候选比例57.5487%→50.7902%；FT来源窗仍有2异常，自动参考候选最大偏差仍26.85/18.29秒，最差会议WER退化。`aligned`只表明通过heuristic，不能当准确率、校准置信度或已知speaker。failed始终双null；不追求100%对齐、不调门槛、不再训练、不碰test。

## 独立模型包

导出到全新ignored `Dataset/bundles/...`：20份固定资产，加最后发布的`bundle.json`。ASR目录含选中model/config/generation_config与原base的8份processor/tokenizer文件；alignment目录保留官方7文件（含model card）；根目录有Apache-2.0文本与归属/修改NOTICE。manifest包含完整字节/SHA清单、模型版本/weight_identity、政策、执行source兼容指纹和export provenance。479+424个safetensors tensor名字/shape/dtype锁定；CPU preflight逐tensor扫描有限性，使用NumPy/tokenizers，不import Torch/Transformers或CUDA。

只在显式export调用内读取旧训练run/checkpoint以证明选中身份；导出后validate/preflight/load/infer仅需bundle和代码。包不含optimizer、RNG、训练cache、音频、参考、既有预测、AMI索引或旧emissions。完整weight_identity只含配置/旧binding元数据及hash，没有标签正文或机器绝对路径。所有正常推理不import实验包、不读旧run/dev结果，不隐式下载或fallback。

bundle资产清单、manifest结构、精确目录集合和安全路径均校验，拒绝链接、traversal、额外文件/空目录和坏hash。不能覆盖现有bundle或run；复制取消保留不完整目录与failure，不会有成功manifest。CPU preflight不声称已完成GPU严格加载，实际runtime再检查四个loading列表全空、模型配置和真实tokenizer English/transcribe prefix编码。

## 环境与操作

Python3.11+；已用环境为Python3.12、torch2.10.0+cu128、transformers4.57.6、safetensors0.7.0、numpy2.3.4、tokenizers0.22.2、huggingface-hub0.36.2。普通CI仅安装backend与`requirements-metadata.txt`，不安装Torch/Transformers。可先在独立venv安装backend requirements和本目录`requirements-runtime.txt`，再显式安装`requirements-cuda.txt`的官方CUDA12.8 Torch wheel。历史ASR依赖文件不改，本目录metadata依赖按实际已装版本固定；Linux等架构Hub的hf-xet转运依赖另固定，离线过程不使用它。

完整模型推理仅支持CUDA:0；CPU仅做校验/metadata和无声学帧的确定性空路径，不提供CPU模型fallback。依赖/设备不符、CUDA不可用或strict loading不完整即失败。模型设置进程全局seed0/deterministic/TF32off/CUBLAS固定配置，未来同进程其它模型需要显式接受这些设置；不承诺跨GPU硬件逐值相同。

```powershell
.venv/Scripts/python.exe SystemCode/models/inference/run.py export --output Dataset/bundles/candidate-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py validate --bundle Dataset/bundles/candidate-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/candidate-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py infer --bundle Dataset/bundles/candidate-v1 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001 --deadline 1800 --save-emissions
```

`infer`也可用`--recording`传内部Recording JSON，代替`--audio/--meeting-id`；输入任意合规16k mono PCM16 WAV，无固定meeting名单。bundle/audio/recording可用绝对路径；CLI相对路径统一锚仓库根，拒绝`..`和链接。输出限定全新Dataset目录。复制bundle到另一路径或分发无`.git`的相同代码不会失效：生产兼容依据执行source/政策，不要求export HEAD、clean工作树或旧实验freeze；可选Git信息仅记录provenance，无Git则null。不相关文档改动不阻断；运行中执行source变化会拒绝返回/发布成功。

输出Recognition、WordTimeline、native raw generation/chunks和字符/失败诊断；`--save-emissions`另存私有log_probs/centers供独立复算。成功`run-summary.json`最后原子发布，含所有文件hash、版本、设备/strict loading/effective config、峰值与释放后allocated/reserved。实际indent/LF JSON、summary/source map及npz header一起纳入字节预算，超限/取消无success。

## 资源与并发

默认独立CLI协作deadline1800秒，可显式缩短，最大21600秒；可调用adapter保留或缩短调用方Context，绝不悄悄延长既有Pipeline的120秒。当前Pipeline没有因本模块变为可用的真实HTTP模型生命周期。

输入上限3600秒/200MiB，Recognition最多50000词、总文字2000000字符，单JSON64MiB、总输出256MiB。ASR预测后、Robust加载前执行原100000 states/8e9 frame-state cells/256MiB估算DP预算；合法一小时音频仍可能超DP并被明确拒绝，不截断/裁窗规避。观察GPU allocated峰值超过26GiB也失败，不自动改精度/batch/门槛；这是完成安全边界检查而非硬件内存预留保证。

模型按Whisper→释放→Robust驻留；每次独立adapter调用后释放模型。整个`Assembly.infer`持同一CUDA:0部署lease，独立asr/alignment调用各持一次；重入、线程、进程或不同bundle争抢同目录均busy，不排队。默认锁在Dataset/runtime/inference-gpu-leases；跨checkout/部署使用同一个绝对`MEETTRACE_GPU_LEASE_DIRECTORY`或`--lease-dir`。API/env自定义目录必须绝对；CLI相对值锚仓库根。它只协调遵守约定的调用，不能阻止外部CUDA程序，不改变驱动exclusive模式。硬杀遗留锁不自动抢占；人工先核其pid/owner已结束、所有部署无运行者，才精确处理该锁。

加载/生成/CTC逐安全边界检查取消和超时，CUDA kernel、一次hash、模型加载不是硬中断；可能在当前操作结束后才响应。异常边界清理原模型/activation traceback帧和自有引用，再抛不携原模型帧的固定类别错误；记录allocated与reserved区别，empty_cache不代表CUDA context消失。真实整场ASR/Robust峰值allocated约681/1805MiB；每阶段关闭后实际allocated33MiB/reserved34MiB，与独立无模型算子暖机baseline一致。便携推理、真实decoder forward后取消及GPU.to后部分加载失败均验证模型weakref释放、lease解除和live allocated回baseline；不声称CUDA context消失。详见A报告，单次87.98秒整场观测不保证未来所有输入在1800秒完成。

## B/C交接

可调用入口是`Assembly(bundle, context)`的`.asr`和`.alignment`，符合既有AsrService/AlignmentService签名，复用WhisperAsrService/CtcAlignmentService。调用者将`.asr.version`和`.alignment.version`填写到`Services.versions`相应字段，其余VAD/speaker/transcript/summary必须由各负责人真实实现或显式demo，不能为凑齐Services伪造服务。

```python
assembly = Assembly(bundle_path, context, lease_dir=shared_absolute_lease_dir)
services = Services(
    versions=Versions(vad=vad.version, asr=assembly.asr.version,
        alignment=assembly.alignment.version, speaker=speaker.version,
        transcript=transcript.version, summary=summary.version),
    vad=vad, asr=assembly.asr, alignment=assembly.alignment,
    speaker=speaker, transcript=transcript, summary=summary)
```

CLI未运行VAD；内部空`SpeechIntervals`只是既有whole-audio适配器不使用的placeholder，不是实际“无语音”预测，不得送入Pipeline冒充VAD结果。ASR/alignment保留原音频秒轴、原word_id/text/order/model_version及transcript revision；时间失败不补零、不插值，不从粗segment猜词时间。B做speaker/merge时保留unknown/needs_review；C界面/导出须展示未知时间、不给failed词伪回听锚点。原有公共契约仍约束后续合并结果。

原创手工合成接口例见[Recognition](examples/recognition.synthetic.json)、[WordTimeline](examples/words.synthetic.json)和[说明](examples/README.synthetic.json)，包含正常候选、unsupported与支持文字但未知时间；不是模型输出或真实录音。批量验证可逐个自选输入调用相同CLI到不同新输出目录，逐summary的success/versions/hash及failed计数核验；不要复用一个已存在目录，不用dev索引或旧预测驱动正常推理。

## 尚待integration

仍需B/C真实VAD/speaker/merge服务、按本版本装配的模型生命周期与任务队列/超时策略、HTTP runner接线、ready/health状态、持久化/失败恢复、前端未知时间处理，以及LLM/summary retry/export的真实流程。当前不实现这些内容，不发消息给B/C，不切换普通HTTP queued/vad或`processing_ready=false`。本步骤的模型包与adapter验收不能替代这些后续工作。

## 已验收包与复现

当前本地正式包为`Dataset/bundles/a-preintegration-candidate-v2-retry1`，manifest SHA `9a2dd5ab47475465fcef581d02fd522dd54146e579bebd8745dc840d90a433e3`。上面的candidate-v1命令是新目录示例；现有包可直接validate/preflight/infer，不能再次export覆盖。模型权重不进Git：持有授权本地原资产者可显式export；分发时由维护者离线提供整个包及本报告SHA清单，接收方先validate/preflight，不能只拷贝权重或从网络隐式补文件。首次CUDA初始化故障已在新freeze修复；Windows受限sandbox权限失败保留证据，用必要文件权限在fresh目录重跑。任何新导出兼容身份均由实际执行source决定，验收后文档提交不改变它。
