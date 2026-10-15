# 固定CTC路径的门槛对照

放宽geo/peak门槛能增加候选，也会新增明显时间风险。最宽预注册臂从8195/16135（50.7902%）增至9955/16135（61.6982%），新增1760词；其中global自动参考配对1409、未配对unknown351。新增配对中点偏差P90为.2225秒、最大15.4575秒，>1/>2秒为14/5；终点偏差P90更大，为.4595秒，>1/>2秒为43/11。结果不支持把61.6982%当准确率，或只凭working单例切换默认门槛。

协议/命令见[README](meettrace_threshold_ablation/README.md)，全部脱敏meeting/pooled分母、起点/终点/中点分位数与计数、风险交并、病例IDs及证据SHA见[summary](threshold-ablation-v1.summary.json)。真实文字、参考、音频、逐字符原始诊断与HTML仅存ignored Dataset；未主观听音。

## 冻结条件与控制

clean执行freeze为`f203f113c04b8cb25e9e1d9d1c2c95a9e6ef843d`，实验identity为`6630adfc64999c0264cfd9c6e501e7eda07ae07eaecb90ea96c7f61f201edac2`；identity由`canonical_hash({"protocol": PROTOCOL, "sources": execution_freeze.source_sha256})`派生，不含Git HEAD。184份历史非Markdown资产逐SHA不变，包括生产inference与旧ASR/alignment/实验源码、公共schema/config及CI/依赖；新执行源码测量期间未改。

Whisper选中epoch1/update66文字与词ID/顺序、Robust-Libri模型/全局CTC路径、所有raw时间和字符统计固定。仅改变geo/peak两项拒绝谓词，不调用ASR或声学模型，不用GPU、下载、训练或访问test。baseline精确复现8195/16135、62578 normalized chars、113 unsupported、来源窗异常2/max10.10246875秒。原时长、occupancy、OOV、no_path、边界和internal_blank门槛保留；旧diag无first/last/internal-gap，blind仅绑定原blank flag，不冒称重算。主审另用原概率与targets独立重放四场所有CTC路径/字符/gates，精确通过。

9臂在代码提交前预注册：geo .5/.35/.2/.1 × peak .2/.1，加geo.5/peak0。geo≤peak，所以geo≥.2时peak .1/.2冗余，仅去peak也数学冗余；这些是负控制，不是9个独立有效选择。全部mask单调、baseline原passed零丢失、逐词raw identity一致；共同词自身时间没有改善，整体分布变化只因候选组成变化。

blind的9×4臂全部发布且strict reload后才解析参考正文。四场global/native-local lexical edit path由同一冻结文字独立重建，精确等于旧FT配对；参考键保留meeting/agent/event/token实例。最后发布的blind与diagnostic摘要SHA分别为`701184d32121f5872a3b4d9eafef72dd981d664be58816840b4aae7594a8c799`和`acccee8484299879c9aa61c6bf3d2207bf2f5836f97ec16a251c8d5b3f4ef520`。主审独立验证所有mask、三种误差、实际行池化、editops、风险交并、病例选择及全部52份PCM；三份proof的SHA在summary。

## 候选与新增集合

| geo / peak | 候选/raw | 候选率 | 新增 | global新增配对 / unknown |
| --- | ---: | ---: | ---: | ---: |
| .5 / .2（baseline） | 8195 / 16135 | 50.7902% | 0 | 0 / 0 |
| .35 / .2 | 8751 / 16135 | 54.2361% | 556 | 473 / 83 |
| .2 / .2 | 9376 / 16135 | 58.1097% | 1181 | 978 / 203 |
| .1 / .2 | 9380 / 16135 | 58.1345% | 1185 | 979 / 206 |
| .1 / .1 | 9955 / 16135 | 61.6982% | 1760 | 1409 / 351 |

.5/.1和.5/0均等于baseline；.35/.1等于.35/.2；.2/.1等于.2/.2。所有臂supported分母16022、raw分母16135不变；最宽臂仍6180词失败双null。表中unknown是未获该自动lexical配对，不等于真错词或人工误放。完整支持分母候选率及各臂失败原因见summary。

| meeting（固定raw） | baseline | .35/.2 | .2/.2 | .1/.2 | .1/.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| ES2011a（2790） | 968 | 1060 | 1161 | 1161 | 1240 |
| ES2011b（4405） | 2417 | 2556 | 2748 | 2751 | 2911 |
| ES2011c（4531） | 2638 | 2811 | 2971 | 2972 | 3125 |
| ES2011d（4409） | 2172 | 2324 | 2496 | 2496 | 2679 |

## 时间一致性与终点风险

以下为global新增lexical配对的绝对偏差，按实际token-pair行池化，不均值会议分位数。其余raw/candidate/baseline_stable、新增及native-local完整起/终/中median/P90/P95/max、>.2/>1/>2秒均保留在summary。

| geo / peak | 新增配对 | 中点P90 / max秒 | 中点>1 / >2 | 终点P90 / max秒 | 终点>1 / >2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| .35 / .2 | 473 | .1475 / 4.6175 | 4 / 2 | .3275 / 4.8375 | 9 / 4 |
| .2 / .2 | 978 | .2055 / 4.6175 | 7 / 2 | .4235 / 4.8375 | 26 / 5 |
| .1 / .2 | 979 | .2045 / 4.6175 | 7 / 2 | .4215 / 4.8375 | 26 / 5 |
| .1 / .1 | 1409 | .2225 / 15.4575 | 14 / 5 | .4595 / 15.5075 | 43 / 11 |

最宽臂新增起点P90 .1125秒、max15.4075秒，>1/>2为7/2；起点较小不能掩盖终点拖长。global候选整体中点>1/>2由24/3升至38/8，P90 .1325→.1475秒；baseline稳定集每个词时间完全不变，原最大26.8525秒仍保留。native-local最宽新增1406配对，中点P90 .2150/max4.6175秒、>1/>2为12/3；与global的差异表明配对范围/重复词实例会影响代理统计，不能选较好scope冒称gold。

所有臂来源窗异常仍只有原`ES2011a/asr-000665`和`asr-001746`，gap1.19753125/10.10246875秒；新增source-disjoint为0。这个窄来源约束没有覆盖全部时间错误：新增global中点仍有15.46秒偏差。source无异常不能证明时间正确。

## working与全部坏case

预声明焦点`ES2011b/asr-001225`（working）raw615.38246875..615.68246875秒，自动参考615.34..615.67秒，起/终/中绝对差约.04247/.01247/.02747秒。I geo约.394、N geo/peak约.180、G geo约.441；W/O/R/K通过原门槛，词时长/blank均未触发。因此只去peak新增0；geo.2仍因N拒，geo.1/peak.2因N peak拒，只有geo.1/peak.1放行。它支持存在低score但与自动参考接近的误拒代理，不构成人工正确性标定或全体放宽依据。

代码冻结的五层病例各最多3个，按固定seed+meeting+wordID的SHA排序，与working及原2异常合并后15例。层含接近自动参考的score-only拒词、non-equal词、重复token、raw>1秒尾部及原passed控制；选样发生在blind后，不参与mask。病例与全部新增尾部未删不利结果，60私有artifact含52份精确原PCM、完整source/raw失败链、landing与参考/同模型greedy上下文及HTML。全部新增起/终/中任一>1秒pairrows290、>2秒66跨臂/scope重复，不能当290/66个独立词或误放；完整逐行清单在Dataset。

最宽新增1760词的global风险层为：non-equal/未配对unknown各351、整场频次>1的参考token1321、scope参考键不一致6、参考重叠318、中点>1秒14、零时长参考0、source-disjoint0。各层重叠，union为1694，不能逐项相加；重复token是很宽的常见词层，本身不意味着错配。所有层intersection为0，pairwise交集完整保留。union也不能称误放率或置信度。自动参考、editpath歧义、重叠语音与未知配对均限制标定；没有人工真误放率、独立gold或测试集推广结论。

## 验证与后续

41项新增原创离线测试、完整792通过/2项Windows权限skip/2warning，47infra、checker245及pip/diff检查通过。覆盖实际synthetic CTC、完整blind→diagnose→精确PCM、单坏字符、所有非score门槛、rehashed篡改/来源漂移、空source/重复multi-token reference、池化/交并、最终fsync取消/字节预算及不可撤回成功发布。真实两阶段CPU运行成功，用时约11.62/17.40秒；不作跨任务性能结论。

本实验只提供固定网格的覆盖—风险对照，不据此改变生产bundle或默认服务，不把最宽臂定为新默认。后续若要选择生产门槛，需要另行授权明确目标、具代表性的人工时间审核及独立标定/验收；ASR词错与遗漏不能靠放宽CTC mask修复。原ASR WER与原passed词时间在本实验完全不变。

改进整体识别/对齐的优先级应先区分文本错与时间错：先人工校准少量既有分层病例，自动reference并非gold；no-timestamp训练/native时间戳推理差异目前只是待固定协议对照的假设，epoch2/3已退化，不宜盲目增加epoch。更强Whisper模型的固定protocol对照、更多独立远场train系列及后续训练，都应作为另行授权的独立任务，保留dev/test隔离。当前提交范围仅门槛实验、审查和CI合并。
