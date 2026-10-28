# 默认微调 Whisper medium 推理交接

本页仍是已发布默认整段 ASR + Robust 全局 CTC。A 未发布的本地 turn/segment 候选共享同一 medium/v5，默认不调用 Robust、不生成 WordTimeline。 参见[处理路线、调用前提与验证边界](../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

本模块装配已选 Whisper 与固定 Robust 全局 CTC，提供模型包、CPU 预检、通用 CLI 和 ASR/AlignmentService。默认独立 CLI/Assembly 使用 medium profile；显式 HTTP 模型模式通过后端 processing 模块复用这些适配器，接入真实 TCN VAD 与 B speaker/词级合并。普通启动仍只准备音频；摘要未配置。本机真实GPU/HTTP有限功能验收已通过，模型质量benchmark与完整会议摘要质量验收另行执行。见[后端说明](../../backend/README.md)。

## 候选与不确定性

当前 ASR 为 `whisper-medium-ft-v5-a594e9c8ec1cb87a8032230331773901`，来自 OpenAI Whisper medium revision `abdf7c39ab9d0397620ccaea8974cc764cd0953e`，本地全量微调 update 252，权重 SHA `e0596a7b6a1f4271eb4faf40032faf31e5e80407a3ed39a1986096176352b6e4`。30 秒外窗、English/transcribe、FP16/eager；使用冻结 v5 参考无关有限解码控制，按原始执行证据与输出异常分类触发固定 prefix/tree 控制，所有完整候选失败则原样保留 primary 并标 unresolved，literal 空格连接，不去重删词。粗 segment 不是词时间。对齐固定Robust-Libri revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`、权重SHA `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`，F32 CUDA/eager/官方all-one mask，复用原全局CTC和全部posterior/时长/blank门槛。独立alignment版本由bundle、政策及执行source共同计算，不冒充旧实验版本。

`aligned` 只表明通过声学门槛，不能当作准确率、校准置信度或已知 speaker；长时间偏移仍可能出现。failed 始终双 null，B/C 应保留未知时间和回听提示。准确度实验、参数对照和逐轮结果保留本地，integration 后再汇总最终报告。

## 独立模型包

导出到全新ignored `Dataset/bundles/...`：20份固定资产，加最后发布的`bundle.json`。ASR目录含选中model/config/generation_config与原base的8份processor/tokenizer文件；alignment目录保留官方7文件（含model card）；根目录有Apache-2.0文本与归属/修改NOTICE。manifest包含完整字节/SHA清单、模型版本/weight_identity、政策、执行source兼容指纹和export provenance。947+424个safetensors tensor名字/shape/dtype锁定；CPU preflight逐tensor扫描有限性，使用NumPy/tokenizers，不import Torch/Transformers或CUDA。

只在显式export调用内读取选中训练identity/binding/plan和selection pointer以证明选中身份；导出后validate/preflight/load/infer仅需bundle和代码。包不含optimizer、RNG、训练cache、音频、参考、既有预测、AMI索引或旧emissions。完整weight_identity只含配置/训练binding与选择文档hash元数据及hash，没有标签正文或机器绝对路径。所有正常推理不import实验包、不读旧run/dev结果；模型获取仅限下述显式入口与固定发布来源，不切换模型或fallback。

bundle资产清单、manifest结构、精确目录集合和安全路径均校验，拒绝链接、traversal、额外文件/空目录和坏hash。不能覆盖现有bundle或run；复制取消保留不完整目录与failure，不会有成功manifest。CPU preflight不声称已完成GPU严格加载，实际runtime再检查四个loading列表全空、模型配置和真实tokenizer English/transcribe prefix编码。

## 固定 Hugging Face 发布与首次获取

新默认路径为 `Dataset/bundles/medium-hf-v1`；旧 `medium-http-v1` 保留，不修改其 manifest。公开发布来源由 `SystemCode/config/inference-release.json` 固定 `repo_id`、40 位 commit revision、manifest 字节数与 SHA-256；部署以该配置中的实际 pin 为准，不使用浮动 main/tag，不需要 Hugging Face 登录或 token。未配置有效 pin 时明确失败。

A 包已发布到[公开 Hugging Face 仓库](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium)，固定 revision 为 `d287824cdc743418f36a47d96e4025202950f644`（[固定文件树](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium/tree/d287824cdc743418f36a47d96e4025202950f644)）。已完成上传及匿名远端22文件核验（21份包文件与独立model card）；manifest为26383字节、SHA-256 `dcd108a7febd018c307b4939a590f3214b0609ebd72caa37bb74719c43e59bec`。匿名冷下载已验证：21份包文件完整获取，20份资产hash均与源包一致；禁用下载transport及release读取后再次命中有效本地包，验证离线优先。短音频真实GPU ASR+CTC也已通过，模型/策略hash未变；这些是有限功能验证，不代表准确率提升。须取得包含自动下载实现与固定发布配置的代码版本后按本页操作，并重启后端。

已有完整且有效的本地包优先使用，运行不联网。仅当目标目录不存在时，显式 HTTP 模型模式的后台准备、`Assembly(...)` 构造及 CLI `infer` 获取完整 A 推理包：20 份资产加 `bundle.json`，包含微调 Whisper medium、固定 Robust-Libri、processor/tokenizer 及许可证。首次约下载 4.3 GB；需网络、足够磁盘及首次准备时间。下载只接受固定白名单资产，逐项核验字节数/SHA，并通过完整 bundle 校验后原子发布。同一路径并发获取受独占锁保护；已有坏包或不完整包直接失败，不静默覆盖或修复，残留锁需核实原进程结束后由操作员处理。

普通后端启动和 health 请求不下载。显式模型模式准备期间 health 为 not_ready，准备完成后仍须通过其余依赖/模型检查；失败后修复并重启。`validate`/`preflight` 只用于已有包，首次部署可先显式启动模型模式等待准备，再运行这两项离线检查。新代码需重启后端生效。B/C 的 TCN 与 speaker 资产仍按各自已有方式交付，不在此次 A 公开包中；公开包不包含会议音频、转写或训练状态。

## 环境与操作

Python3.11+；已用环境为Python3.12、torch2.10.0+cu128、transformers4.57.6、safetensors0.7.0、numpy2.3.4、tokenizers0.22.2、huggingface-hub0.36.2。普通CI使用Python3.11，仅安装backend与`requirements-metadata.txt`，不安装Torch/Transformers。完整HTTP模型环境使用[后端安装步骤](../../backend/README.md)：先从官方cu128索引安装torch与torchaudio 2.10.0，再安装`SystemCode/backend/requirements-models.txt`。该汇总文件包含backend、inference、speaker与TCN依赖，不把CUDA索引用于其它PyPI包。历史ASR依赖文件不改，本目录metadata依赖按实际已装版本固定；Linux等架构Hub的hf-xet转运依赖另固定，离线过程不使用它。

完整模型推理仅支持CUDA:0；CPU仅做校验/metadata和无声学帧的确定性空路径，不提供CPU模型fallback。依赖/设备不符、CUDA不可用或strict loading不完整即失败。模型设置进程全局seed0/deterministic/TF32off/CUBLAS固定配置，未来同进程其它模型需要显式接受这些设置；不承诺跨GPU硬件逐值相同。

```powershell
.venv/Scripts/python.exe SystemCode/backend/run.py --model-services
```

全新使用者先准备[B speaker资产](../speaker/README.md)（私有GitHub Release需要仓库权限，另有固定公开HF snapshot）；C的TCN资产已随仓库提供。上面的显式启动会自动获取缺失的A包，等待health报告就绪后可停止服务并离线检查。`export`仅供持有原始选定资产的发布者离线打包，不是全新安装的第一步：

```powershell
.venv/Scripts/python.exe SystemCode/models/inference/run.py validate --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py preflight --bundle Dataset/bundles/medium-hf-v1
.venv/Scripts/python.exe SystemCode/models/inference/run.py infer --bundle Dataset/bundles/medium-hf-v1 --audio Dataset/inputs/meeting.wav --meeting-id user-meeting-001 --output Dataset/runs/inference/user-meeting-001 --deadline 1800 --save-emissions
```

`infer`也可用`--recording`传内部Recording JSON，代替`--audio/--meeting-id`；输入任意合规16k mono PCM16 WAV，无固定meeting名单。bundle/audio/recording可用绝对路径；CLI相对路径统一锚仓库根，拒绝`..`和链接。输出限定全新Dataset目录。复制bundle到另一路径或分发无`.git`的相同代码不会失效：生产兼容依据执行source/政策，不要求export HEAD、clean工作树或旧实验freeze；可选Git信息仅记录provenance，无Git则null。不相关文档改动不阻断；运行中执行source变化会拒绝返回/发布成功。

输出Recognition、WordTimeline、primary/raw trace/v5控制选择与chunks和字符/失败诊断；`--save-emissions`另存私有log_probs/centers供独立复算。成功`run-summary.json`最后原子发布，含所有文件hash、版本、设备/strict loading/effective config、峰值与释放后allocated/reserved。实际indent/LF JSON、summary/source map及npz header一起纳入字节预算，超限/取消无success。

## 资源与并发

默认独立CLI协作deadline1800秒，可显式缩短，最大21600秒；可调用adapter保留或缩短调用方Context。同步Pipeline默认仍为120秒；显式HTTP模型模式由父进程对配置的worker期限执行硬超时，详见后端说明。

输入上限3600秒/200MiB，Recognition最多50000词、总文字2000000字符，单JSON64MiB、总输出256MiB。ASR预测后、Robust加载前执行原100000 states/8e9 frame-state cells/256MiB估算DP预算；合法一小时音频仍可能超DP并被明确拒绝，不截断/裁窗规避。观察GPU allocated峰值超过26GiB也失败，不自动改精度/batch/门槛；这是完成安全边界检查而非硬件内存预留保证。

模型按Whisper→释放→Robust驻留；每次独立adapter调用后释放模型。整个`Assembly.infer`持同一CUDA:0部署lease，独立asr/alignment调用各持一次；重入、线程、进程或不同bundle争抢同目录均busy，不排队。默认锁在Dataset/runtime/inference-gpu-leases；跨checkout/部署使用同一个绝对`MEETTRACE_GPU_LEASE_DIRECTORY`或`--lease-dir`。API/env自定义目录必须绝对；CLI相对值锚仓库根。它只协调遵守约定的调用，不能阻止外部CUDA程序，不改变驱动exclusive模式。硬杀遗留锁不自动抢占；人工先核其pid/owner已结束、所有部署无运行者，才精确处理该锁。

加载/生成/CTC逐安全边界检查取消和超时，CUDA kernel、一次hash、模型加载不是硬中断；可能在当前操作结束后才响应。异常边界清理原模型/activation traceback帧和自有引用，再抛不携原模型帧的固定类别错误；记录allocated与reserved区别，empty_cache不代表CUDA context消失。本次 medium 默认切换的 CPU 检验与后续有限 GPU parity 验收分别记录，不沿用旧 small 的耗时或显存数字。既有运行证据留本地；处理耗时随输入变化，不保证所有录音在1800秒内完成。

## B/C交接

可调用入口是`Assembly(bundle, context)`的`.asr`和`.alignment`，符合既有AsrService/AlignmentService签名，复用WhisperAsrService/CtcAlignmentService。调用者将`.asr.version`和`.alignment.version`填写到`Services.versions`相应字段，其余VAD/speaker/transcript/summary必须由各负责人真实实现或显式demo，不能为凑齐Services伪造服务。

```python
assembly = Assembly(context=context, lease_dir=shared_absolute_lease_dir)
services = Services(
    versions=Versions(vad=vad.version, asr=assembly.asr.version,
        alignment=assembly.alignment.version, speaker=speaker.version,
        transcript=transcript.version, summary=summary.version),
    vad=vad, asr=assembly.asr, alignment=assembly.alignment,
    speaker=speaker, transcript=transcript, summary=summary)
```

CLI未运行VAD；内部空`SpeechIntervals`只是既有whole-audio适配器不使用的placeholder，不是实际“无语音”预测，不得送入Pipeline冒充VAD结果。ASR/alignment保留原音频秒轴、原word_id/text/order/model_version及transcript revision；时间失败不补零、不插值，不从粗segment猜词时间。B做speaker/merge时保留unknown/needs_review；C界面/导出须展示未知时间、不给failed词伪回听锚点。原有公共契约仍约束后续合并结果。

原创手工合成接口例见[Recognition](examples/recognition.synthetic.json)、[WordTimeline](examples/words.synthetic.json)和[说明](examples/README.synthetic.json)，包含正常候选、unsupported与支持文字但未知时间；不是模型输出或真实录音。批量验证可逐个自选输入调用相同CLI到不同新输出目录，逐summary的success/versions/hash及failed计数核验；不要复用一个已存在目录，不用dev索引或旧预测驱动正常推理。

## HTTP 集成与剩余验收

显式HTTP模型模式已提供持久队列、可终止worker、owner/CAS恢复和health1.2.0就绪语义，默认普通启动仍停queued/vad。摘要/LLM不在本次装配范围，转写成功后如实保存partial_success与无摘要状态。此集成不改变算法、模型权重或冻结门槛。

2026-10-28 本机真实GPU/HTTP有限功能验收覆盖60秒语音、2秒静音及完整ES2011a（1113.845375秒），并验证取消、导出/Range及停服后checkpoint恢复。完整会议的Recognition words和对齐words与原冻结整段对照完全一致；恢复未重复执行ASR或创建第二转写版本，结束后无活跃worker/queue或GPU lease。新部署包的20份资产及政策与旧包相同，CPU preflight检查1361个tensor有限性。详细receipt仅保留本地；这些结果不构成质量benchmark、LLM接入或跨平台验收。

## 默认 profile 与历史复现

`meettrace_inference/default.profile.json` 保存默认相对路径 `Dataset/bundles/medium-hf-v1`。CLI 的 validate/preflight/infer 省略 `--bundle` 时和 `Assembly(context=context)` 使用此路径；显式 `--bundle` 仍受当前 medium 选择锁验证。坏 hash、源身份不兼容或 CUDA 不可用均明确失败，绝不回退 small。

当前发布包由显式 export 构建；CPU validate/preflight 仅离线校验已有包，不触发下载、不访问原训练目录，运行只需包及相同执行代码。新 provenance 用真实 medium training_identity、binding、plan 和选择 pointer 的文档 hash，未伪造旧 run/checkpoint schema。原 pointer 是选择时的历史事实，不改写；默认采用另记本地 receipt。

旧 small 的 models/asr Config/LOCK/native/baseline、旧 bundle 和冻结结果保持历史身份。修改前执行源及公共配置文档归档在 ignored `Dataset/local-research/medium-default-switch-v1/legacy-source`，其 `archive.json` 记录每个原路径、字节和 SHA。历史重放在 commit `509390e` 的独立 checkout 使用此归档树覆盖对应源路径，配原始 Dataset 包；不使用当前 medium 源加载旧 small 包。准确度实验与选择证据不发布，当前不写最终报告。

历史默认包 v2 仅迁移执行源字节（EOF 格式整理及默认包路径）；ASR 权重身份与 v5 控制算法不变。v1 包、执行源快照与当时通过的两窗口 GPU parity 证据保留在本地，v2 当时完成 CPU validate/preflight；这些历史记录与本次HTTP功能验收分开。


2026-10-28 历史 HTTP 部署包为 `Dataset/bundles/medium-http-v1`，使用与旧 medium-default-v2 相同的已选权重、processor 与冻结政策重新离线导出。旧包保留且不可覆盖。health/服务契约等执行源变化要求新的 source binding，并产生新的 bundle/alignment 部署身份；不得编辑旧manifest或绕过兼容检查。先将依赖和本地资产准备好，再运行本页 validate/preflight 与后端显式模型模式。本文旧包v2与历史parity记录为历史，不构成本次真实HTTP/GPU验收。
