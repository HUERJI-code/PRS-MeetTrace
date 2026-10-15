# Whisper small 开发集漏词排查与显式原生时间戳协议

2026-10-15。本次核查冻结ES2011a/b/c/d的原音频、参考标注、212个30秒窗口及评分，**未发现音频分块漏样本、标签读取或WER算术错误**。严重漏词可在相同原窗重现；改变窗口上下文或启用Whisper原生时间戳协议能改变覆盖，正常EOS不代表整窗内容完整。未进行主观听音，不能仅凭能量或同模型输出断言可懂度或参考答案语义正确。

## 核查与预声明样例

历史基线仍为 **7480/16390=45.6376%**（S1217/D6092/I171），见[历史实验](whisper-small-dev-baseline.md)。原默认Config/Runtime/CLI、normalizer、reference排序及预测均不修改。原音频和标准PCM的四场完整文件hash相同，且与prediction绑定；212窗连续覆盖无重叠、无缺帧，最终不足30秒窗保留真实样本数。全部16237个lexical事件的NXT ID、文字和起止时间与源XML逐项相同，归一化后16390词；125个源事件拆为多个计分token，净增加153词。这验证数据转换忠实度，不证明上游标注、自动词时间或单远场可听内容没有歧义。

预声明每场选最大D数量窗、最长连续D run起点窗、至少30参考词的最低D/ref控制窗；平局取最早，重合去重，共10例（6困难例、4控制）。D来自整场最短编辑路径，并按参考词起点归窗。hyp只保留chunk索引，没有词时间；重复和重叠词可能使编辑路径归因平移。尤其a-c001虽然全局归因D=0，单独按参考起点裁窗评分仍有32错误，因此“低D控制”不等于局部低WER控制。所有样例都是**reference-assisted离线诊断**，不能据此估计corpus收益。

| Case | 原音频秒区间 | 选择原因 | Ref词 | 全局归因D | 原Hyp词 | 原窗局部错误 | 同原窗native局部错误 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ES2011a-c027 | 810–840 | 最大D | 115 | 88 | 25 | 91 | 52 |
| ES2011a-c036 | 1080–1110 | 最长run | 74 | 66 | 8 | 67 | 34 |
| ES2011a-c001 | 30–60 | 低D控制 | 39 | 0 | 24 | 32 | 26 |
| ES2011b-c043 | 1290–1320 | 最大D | 129 | 124 | 9 | 126 | 56 |
| ES2011b-c035 | 1050–1080 | 最长run | 108 | 104 | 4 | 105 | 48 |
| ES2011b-c022 | 660–690 | 低D控制 | 93 | 4 | 89 | 8 | 9 |
| ES2011c-c024 | 720–750 | 最大D、最长run | 138 | 131 | 5 | 133 | 35 |
| ES2011c-c006 | 180–210 | 低D控制 | 96 | 4 | 92 | 7 | 7 |
| ES2011d-c029 | 870–900 | 最大D、最长run | 132 | 129 | 2 | 130 | 76 |
| ES2011d-c002 | 60–90 | 低D控制 | 43 | 3 | 47 | 17 | 26 |

原窗10/10逐字复现基线。39次原窗/移窗/15秒上下文诊断的音频均直接复制PCM16原始字节，记录精确sample偏移、帧数、WAV/PCM hash、逐秒RMS、peak、zero/clipping比例。全部原窗后15秒每个1秒格RMS均非零（全样例最小约0.000842 FS），10原窗clipping均0；可排除这些样例后半段全为数字零；当前PCM未触及满量程，不能排除源录音较低电平削波、低声、噪声、混响、重叠或不可懂语音。

移窗不是稳定修复：c024前移/后移5秒显著增加与参考路径匹配的词，d002控制前移5秒却从47词降至5词；a036后移受文件末尾clamp，真实起点1083.845375秒而非1085秒，Hyp只剩1词。所有变体都显示自身实际span的参考子集、编辑计数及原D token在共同区间的equal-path匹配，不能只用输出词数称“找回正确词”。native困难例改善，而控制也存在退化，故不据10例自动改默认协议。

## 评分、重叠与表记

整场固定评分7480错误；将每个参考词按起点独立归30秒窗再单独评分会得到7592错误，相差112，说明跨窗对齐会改变归因，但不能解释6092个删除。主结果保留整场评分，不删除filler、改参考或挑容易区域。overlap定义为与另一agent的lexical word时间有正交集，不采用包含停顿的segment交集；词时间来自上游forced alignment，不是本次人工精确声学边界。

| 分层 | 参考词 | 归因D | D/Ref |
| --- | --- | --- | --- |
| 无跨agent词重叠 | 11886 | 3330 | 28.02% |
| 有跨agent词重叠 | 4504 | 2762 | 61.32% |
| 距内部30秒切点至少2秒 | 14181 | 4969 | 35.04% |
| 距内部30秒切点不足2秒 | 2209 | 1123 | 50.84% |

录音起点不计作内部切点。重叠与切点附近的删除比例较高，但大部分D仍在切点2秒范围外；这些只是给定上游时间与最短路径下的相关性，不能单独证明原因。全局单流有229对相邻相同token，包含跨agent或真实重复的可能，不能自动视为冗余。

明确词表uh/um/er/erm/hmm/mm/mhm共488词、归因D438；yes/yeah/ok/okay/right共780词、D544。两类及其它分层可能重叠，不相加当作独立错误来源。带撇号的源事件对应801个归一化token、D311，多token源事件对应278token、D170。参考token未含数字字符（含digit字符token=0），基线Hyp有131个含digit token；当前normalizer不做数字展开，因此存在表记差异，但没有证据将所有这些token直接判为独立数字错误。主评分不展开数字、不删filler，避免隐式更换口径。

## 单一冻结协议的完整开发集对照

只冻结一套`native-timestamp-seek-v1`策略，并对全部四场6293.504125秒音频运行一次，没有参数搜索。外层仍为同一212个无重叠30秒PCM窗；仅启用`return_timestamps=True`、`return_segments=True`及其原生窗内seek，保持English/transcribe、greedy beam1、temperature0、max_new_tokens440、seed0、float16 CUDA0、eager/deterministic、无前窗prompt不变。全部四场audio-only预测保存后才读取参考，以相同16390参考词及原评分规则计分。测试集ES2004不动。

| Meeting | Ref词 | Native Hyp词 | Native S | Native D | Native I | Legacy WER | Native WER | Native推理秒数 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ES2011a | 2474 | 2171 | 396 | 531 | 228 | 48.3428% | 46.6855% | 67.169350 |
| ES2011b | 4614 | 3677 | 422 | 1034 | 97 | 43.1079% | 33.6584% | 104.698919 |
| ES2011c | 4767 | 3691 | 355 | 1175 | 99 | 43.5074% | 34.1724% | 108.318028 |
| ES2011d | 4535 | 3811 | 889 | 868 | 144 | 48.9746% | 41.9184% | 120.153832 |
| Corpus | 16390 | 13350 | 2062 | 3608 | 568 | **45.6376%** | **38.0598%** | 400.340129 |

**6238/16390=38.0598%**，比历史基线少1242错误，绝对下降7.5778个百分点、相对错误减少16.6043%。D减少2484，同时S增加845、I增加397；四场总体均改善，但单窗/控制可能退化，严重漏词和声学困难仍存在。这支持保留经过完整dev验证的可选不同解码协议，不是修复WER公式、音频丢块，也不证明某个单一声学或seek机制是唯一原因。由dev选择的策略不等于held-out test验证，更不是官方AMI benchmark。

395个去重真实raw generation calls说明相对212外窗发生了额外生成/seek；多个native segment共享同一call，不能用段数代替call数，亦不能把全部改善独立归因于seek。394个call以真实EOS结束，**ES2011d c033 [990,1020)的1个call未以EOS结束**，raw序列443token（max_new_tokens=440），保留`possible_token_cap=true`，不隐藏潜在截断。58个粗segment时间越过其输入范围（a3/b20/c22/d13），保留原值和标记，不能作为可靠词边界。原历史基线212窗全部EOS仍成立；EOS只表示正常终止，不是完整转写证明。

正式执行源码提交`cc1da94f662cbd0dff7d5786aebec46150a46b7b`；全部ASR执行模块hash与该提交一致，运行中只补充tests/docs，原始summary的`working_tree_dirty=true`如实保留。只运行这一次完整native实验，不为隐藏dirty重跑。模型/硬件/依赖与历史环境相同，source hash、model/config/manifest/音频/reference/prediction身份见脱敏summary。模型load4.675457秒、合成静音warmup1.052459秒、总wall406.883347秒；逐场含WAV/hash/features/generation/GPU同步，不含load/warmup/评分。Native推理400.340129秒、历史133.422338秒；单机单次且有轻量测试/文档活动，不作为严格性能benchmark。

新增独立显式入口，不改变`run.py baseline`或旧`Config.identity()`：

```powershell
.venv/Scripts/python.exe SystemCode/models/asr/run_native_baseline.py --output Dataset/runs/asr/a-new-native-run
```

该命令显式启动新的完整dev实验，复核现有证据无需重跑。原始本次证据在`Dataset/runs/asr/dev-native-timestamp-seek-v1/`。新protocol/config identity为`e2e0677b26d243e0f8d30b5ec271b2e735a7e8cd65b9581b92a7a0a803d63332`，另保留legacy identity `b9a6f26cf02e6673818feea99f76e17ad44722a4fcc9d2914ee57531bcde26e7`。`NativeWhisperAsrService`使用不同model_version，不能复用旧adapter checkpoint；Recognition保持原时长且只有词ID/文字，无伪词时间。此入口和adapter均为opt-in，普通HTTP不会自动使用。

## 证据、复现与限制

最终样例核查源码为`b2a6cb127cf188fa008123d56cf76ec1dc609416`，运行时全树clean；ignored证据`Dataset/runs/asr/dev-omission-audit-v8/`包含escaped `index.html`（每个实际span的参考/预测和audio控件）、39个PCM摘录、四场逐词映射/编辑路径与summary。未声称通过工具听过音频；可用本地HTML继续人工回听。早期失败/探索目录v1–v7全部保留，不替代最终v8；失败目录没有最终成功summary。

所有录音、真实转录与raw token序列仅保留ignored Dataset。提交的[脱敏数字与hash记录](whisper-small-dev-omission-audit.summary.json)不包含转录/音频。模型仍是既有Whisper small revision `973afd24965f72e36ca33b3055d56a652f456b4d`，没有新下载、微调、test ES2004评分、forced word alignment、HTTP模型生命周期、VAD/speaker/LLM/前端扩展。原生模型粗segment时间可能越过输入末尾，保留原值和越界标记，只作诊断；Recognition仍无词时间。health.processing_ready=false与普通HTTP queued/vad不变。
