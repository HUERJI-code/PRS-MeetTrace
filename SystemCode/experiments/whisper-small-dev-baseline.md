# Whisper small：完整开发集预训练基线（A 第8步）

2026-10-15真实执行，**corpus WER = 7480 / 16390 = 45.6376%**。这是冻结AMI Scenario-only开发子集ES2011a/b/c/d的单远场Array1-01音频基线，不是官方AMI benchmark或held-out test结果。没有微调或声称提升。

| Meeting | 完整秒数 | Ref词 | Hyp词 | S | D | I | WER | 推理秒数 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ES2011a | 1113.845375 | 2474 | 1578 | 242 | 925 | 29 | 48.3428% | 21.113627 |
| ES2011b | 1581.269375 | 4614 | 3046 | 281 | 1638 | 70 | 43.1079% | 37.199203 |
| ES2011c | 1616.064000 | 4767 | 3021 | 266 | 1777 | 31 | 43.5074% | 37.684030 |
| ES2011d | 1982.325375 | 4535 | 2824 | 428 | 1752 | 41 | 48.9746% | 37.425478 |
| Corpus | 6293.504125 | 16390 | 10469 | 1217 | 6092 | 171 | **45.6376%** | 133.422338 |

Corpus用总S/D/I除总ref词，非会议WER平均。原始lexical events为16237；冻结normalizer按标点/连字符拆分等得到16390计分词。删除占主要错误；本次只有预训练单配置测量，不据此推断微调效果。重叠语音强制串为单流、远场录音、30秒固定窗及简易normalizer都会限制结果解释。

代码冻结 `432fc6a7accea65eb8d4e89e23d17d795765f3d4`，运行时working_tree_dirty=false。模型openai/whisper-small revision `973afd24965f72e36ca33b3055d56a652f456b4d`，safetensors SHA256 `1d7734884874f1a1513ed9aa760a4f8e97aaa02fd6d93a3a85d27b2ae9ca596b`；其余文件及bytes见model.lock.json。config SHA256 `b9a6f26cf02e6673818feea99f76e17ad44722a4fcc9d2914ee57531bcde26e7`；manifest SHA256 `b5688862f5bf137bab48f3d6c6ed5d64310276b335062fd31df92e795de11f36`。完整紧凑数字/provenance及每个ASR源文件hash见[机器可读记录](whisper-small-dev-baseline.summary.json)。reference/prediction hash是canonical sorted compact JSON hash，不是原始文件bytes hash。

精确命令（仓库根，项目Python3.12.14虚拟环境）：

```powershell
.venv/Scripts/python.exe SystemCode/models/asr/run.py baseline --config SystemCode/models/asr/baseline.config.json --output Dataset/runs/asr/dev-baseline-v2
```

固定30秒无重叠样本窗，最后一窗补零；无文本prompt、前窗condition、人工VAD/crop、人数或身份提示。全部212窗口和四场完整音频预测先保存，再读取任何reference。原始窗口文字只用空格连接，重复边界文字不去重，无伪词时间。English/transcribe、greedy beam1、temperature0、max_new_tokens440、seed0、eager attention、CUDA0 float16、禁TF32/deterministic。全部212窗口均有真实EOS结束，**0 token-cap windows**。

评分冻结english-ascii-v1：NFKD、去组合音标、casefold、统一弯撇号、删词内ASCII撇号、其它非a-z/0-9转空格并split，不展开数字/缩写、不删filler。reference收集所有speaker lexical events，按(original start_sec, agent ASCII, source word event index)排序；只供评分。RapidFuzz3.14.3固定Levenshtein.editops，空ref WER=null且保留insertions。test ES2004a/b/c/d不推理/评分，留后续冻结最终比较。

设备Windows11 x64，Ryzen7 9800X3D 8核16线程，RAM31.16GiB；RTX5090总32607MiB，driver617.42，sm_120真实CUDA算子验证。torch2.10.0+cu128/runtimeCUDA12.8、transformers4.57.6、safetensors0.7.0、numpy2.3.4。硬件/库不是推断的CUDA Toolkit安装信息，没有全局安装。模型load4.193914秒，一次1秒合成静音warmup0.943483秒，单run总wall139.276444秒；逐场计时含WAV校验/hash、特征、generation、末尾hash并GPU同步，排除load/warmup/评分。本次v2无并行完整CPU测试；仍是单机单次观察，不是严格性能benchmark。

ignored证据在Dataset/runs/asr/dev-baseline-v2：四场prediction/scoring JSON、summary.json和environment.freeze.txt；日志Dataset/asr-dev-baseline-v2.log。音频、reference和全文均不提交。v1保留superseded.json：初版诊断误把Whisper默认去EOS张量当原始序列，所有cap标记不可信；改为官方API return_dict_in_generate=True保留prefix/EOS后运行v2。**212逐窗文字及四场全文与v1完全一致**，没有按WER调参或选择更好一次。v1同时运行CPU回归，耗时不用于最终表。

v2已包含adapter极短音频量化边界；最终补充提交仅增加EOS离线回归和文档；若改变解码/模型/normalizer，必须新run新证据，不能沿用此结果。当前未微调、forced alignment、真实VAD/speaker/合并/LLM/前端/导出或完整HTTP模型生命周期；health.processing_ready=false、普通HTTP queued/vad保持不变。后续任务按显式授权推进。
