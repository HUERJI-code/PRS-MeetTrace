# Whisper ASR 模块

本页 small 基线保留历史身份。当前默认为 medium/v5 整段 ASR/CTC，另有未发布代码的 A 本地 turn/segment 候选；两者均未接完整 HTTP 模型生命周期。 参见[处理路线、调用前提与验证边界](../../../Miscellaneous/A_PROCESSING_ROUTES.md)。

独立获取、校验和离线运行 openai/whisper-small（多语种small，非small.en），对冻结四场完整dev计算corpus WER。未微调、forced alignment或实现真实VAD/speaker/合并/LLM/前端/导出。普通HTTP仍queued/vad，health.processing_ready=false及模型生命周期状态不变；不代表完整pipeline ready。

## 安装与获取

先装后端requirements，再在仓库虚拟环境安装可选ASR依赖；CI仅增加RapidFuzz，不装torch/transformers或模型。所有缓存、权重和运行文字在ignored Dataset。

```powershell
.venv/Scripts/python.exe -m pip install -r SystemCode/models/asr/requirements-cuda.txt --cache-dir Dataset/cache/pip
.venv/Scripts/python.exe -m pip install -r SystemCode/models/asr/requirements-runtime.txt --cache-dir Dataset/cache/pip
.venv/Scripts/python.exe SystemCode/models/asr/run.py download
.venv/Scripts/python.exe SystemCode/models/asr/run.py validate
```

[官方PyTorch安装表](https://pytorch.org/get-started/previous-versions/)提供torch2.10.0 CUDA12.8 Windows/Linux wheel；[Blackwell说明](https://pytorch.org/blog/pytorch-2-7/)确认CUDA12.8支持。本机实际sm_120 kernel执行通过。Transformers4.57.6、safetensors0.7.0为主动固定版本，并非声称最新。[Whisper API](https://huggingface.co/docs/transformers/v4.57.3/en/model_doc/whisper)。没有全局环境或CUDA Toolkit修改。CPU须显式device=cpu/dtype=float32和同版本CPU torch，本次未测CPU；CUDA失败无自动fallback。

model.lock.json固定revision973afd24965f72e36ca33b3055d56a652f456b4d及11文件971367937bytes。权重SHA256来自HF LFS，其余SHA256是本次固定HTTPS内容本地观察值。遵循[官方模型Apache-2.0许可](https://huggingface.co/openai/whisper-small/tree/973afd24965f72e36ca33b3055d56a652f456b4d)。AMI归属/CC BY4.0见共享数据README。只用safetensors，无pickle/trust_remote_code。模型约1GB，CUDA wheel2.867GB，安装/缓存另需数GB。

默认Dataset/checkpoints/asr/whisper-small/<revision>/。只有download联网，只允许HTTPS Hugging Face及hf.co下载主机，30秒socket timeout/每文件1800秒deadline。下载到随机临时文件，完整bytes/hash后hard-link原子发布；已存在文件完全核验后复用。中断文件从头重传，完整文件无需网络；部分失败可重跑。Ctrl+C/SIGTERM取消退出130，当前网络read可能等待timeout。只删本次temp；硬杀残留.asr-download-*安全忽略且不加载，不广泛清理。未知文件/目录、symlink/junction或现有内容不符均失败，不能覆盖或换revision。offline validate/infer缺文件即失败，无远程回退。

## 推理与评估

```powershell
.venv/Scripts/python.exe SystemCode/models/asr/run.py infer --config SystemCode/models/asr/baseline.config.json --audio Dataset/prepared/ami-selected-v1/ES2011a.wav --output Dataset/runs/asr/chosen-audio-v1
.venv/Scripts/python.exe SystemCode/models/asr/run.py baseline --config SystemCode/models/asr/baseline.config.json --output Dataset/runs/asr/dev-baseline-v1
```

任意cwd可用绝对脚本路径；相对路径锚定仓库。audio/output限定Dataset内，无..或链接；输出必须新目录，不覆盖证据。config严格拒绝未知字段、其它revision/模型/提示词/采样设置。固定English/transcribe、greedy/beam1、temperature0、max_new_tokens440、seed0、float16 CUDA0、eager attention、deterministic algorithms、关闭TF32及CUBLAS_WORKSPACE_CONFIG=:4096:8。不承诺跨设备逐token相同。

输入仅16k mono PCM16完整音频，按样本[0,480000),[480000,960000),…连续无重叠30秒窗，最后不足30秒由processor补零。独立窗口无前文prompt，无oracle VAD、reference crop、人数或身份提示。按窗用空格串接，保留重复边界文本；窗口可切断词/失去上下文，静音可能幻觉。输入start/end_sample不是词/句时间。使用return_dict_in_generate=True保留原始prefix/EOS，记录token序列长度、EOS与possible_token_cap（未以EOS结束）供审计，不隐去截断。

baseline通过共享audio-only索引跑ES2011a/b/c/d全部6293.504125秒，所有预测保存后才读取reference评分。ES2004 test本步不推理/评分，留最终冻结比较；已有16场数据不修改/重下。

评分自有冻结english-ascii-v1：NFKD、去组合音标、casefold、弯撇号统一、去词内ASCII撇号，其它非a-z/0-9转空格并split；不展开数字/缩写，不删filler，同样处理ref/hyp。全部lexical events按(original start_sec, agent ASCII, source word event index)排序串成单流，不按整位speaker拼接。重叠语音串行排序影响WER；单远场、固定窗及此normalizer意味着非官方AMI benchmark。未来比较须沿用相同口径。RapidFuzz3.14.3 Levenshtein.editops计算最短编辑路径（S/D/I平局按其固定实现）。Corpus WER=sum(S+D+I)/sum(reference words)，不是会议WER平均。空ref WER=null但保留insertions，整体零分母同样null。

ignored每场prediction/scoring JSON含全文与逐窗，summary含audio/reference/prediction/config/model-lock/manifest/normalizer hash、SHA/dirty、命令、依赖/设备/dtype、计数/耗时。一次1秒合成静音warmup与load分别记录；逐场耗时含WAV检查/hash、features/generation/末尾hash，GPU同步，不含load/warmup/评分。失败只保存failure，完成预测保留，未完成run不自动续推，不发布summary。逐次运行结果与准确度研究记录保留本地。

## 第7步适配与离线测试

WhisperAsrService(runtime)符合AsrService：Recording/预测SpeechIntervals/Context -> Recognition，明确使用全音频而忽略speech裁剪。只有稳定word_id/text/model_version，无伪时间；原始duration保持，允许标准化量化<=0.5sample；极短源音频按PreparedAudio的min-one-sample规则保留一个标准样本。调用者须将adapter.version填入Services.versions.asr。每窗及每generation token迭代检查context，返回前检查；load/features/kernel不是硬终止worker。baseline独立6小时deadline，pipeline沿用传入120秒协作deadline，无晚发布。仍需未来真实其它服务/生命周期集成。

test_whisper_baseline.py用原创PCM/stub覆盖配置、hash/download错误/取消/恢复/碰撞、normalizer/S/D/I/corpus、reference顺序、窗口拼接、adapter量化/无词时间、取消无晚发布。CI不接触模型/AMI。

Runtime设置进程级torch随机种子、deterministic algorithms、TF32与CUBLAS_WORKSPACE_CONFIG；同进程其它模型使用者须评估这些固定全局设置。


## Native 与选定模型入口

`NativeRuntime`/`NativeWhisperAsrService` 提供显式时间戳/窗内 seek 协议，具有独立版本；粗 segment 不能作为词级时间。`run_native_baseline.py` 为开发评估入口，结果存本地 Dataset。默认 `run.py` 的配置和服务身份保持独立。

选定微调权重与 Robust-Libri 对齐通过[独立推理模块](../inference/README.md)装配，使用完整模型包进行离线推理和服务交接。准确度实验与逐轮报告只保留本地，integration 后汇总最终报告。

## 历史入口

本目录的 small Config、LOCK、native、训练和 baseline CLI 是冻结的历史复现入口。2026-10-25 起后续项目默认 ASR 为微调 medium full/update 252 + v5，使用 `../inference/` 的独立配置、默认 profile 与包，不经本目录 CLI 隐式切换。
