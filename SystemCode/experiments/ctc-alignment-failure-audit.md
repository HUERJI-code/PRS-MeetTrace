# 固定 dev 低对齐率诊断

本轮没有发现可证明的 CTC 实现错误，也没有足够依据修改默认门槛。低候选率同时涉及声学模型对目标字符支持弱、ASR/参考词面不一致、词表示限制、路径位置歧义及未校准的质量门槛；下述证据分箱不是已确认根因的百分比。交付是可复现诊断和固定病例，默认 v1、ASR 文本、公共19 schemas及历史 A/B 结果均保持。

完整脱敏数字与原产物 hash 见 [summary](ctc-alignment-failure-audit.summary.json)，冻结规则/复现命令见 [协议](meettrace_alignment_audit/README.md)。执行源码在 clean `6cf4ecf8d7c44da8cbe856aa4d3f687a5a75cdb2`，独立 identity `6ae73c364d220e4040ed9118a839c5cb04adc7b6bdda8da0a668193fcafbb7b8`。原始 ignored 证据为 `Dataset/runs/alignment/ctc-failure-evidence-v1/`，成功摘要 SHA `336cfbc02185bf92e3f884803bcfb27a327d6fbdb763a154bc7674bcd50dca54`，运行103.414秒（与回归并行，不是性能基准）。没有重跑 Whisper、GPU forward、下载、训练或访问 test。

## 机械触发与证据分箱

全部13,307个原词保留身份/文字/顺序/ASR版本；v1仍5,530候选、7,777失败。缓存全局 CTC 的 score、resources、每字符 geometric/peak/占用及原轴均精确复现。直接重新聚合 label-state 占用帧，所有字符满足 `geometric <= arithmetic <= peak`；blank 不混入字符平均，字符跨度与占用一致，未发现概率汇总或帧映射错误。

非互斥失败触发：low geometric 7,429、low peak 6,184、long internal blank 317、long word span 59、unsupported 327；没有 long-character-occupancy 触发。这是程序触发计数，不能相加当原因分布。peak>=.2在原geo>=.5条件下数学上冗余，只去peak负控制确实新增0。

以下是按冻结 if 优先级得到的互斥支持性规则箱。底层 flags 单列于 JSON，例如1,232个失败词存在 v1/A/B raw中点spread>.2s，远多于优先级最后落入“位置不稳”箱的21个；10个有潜在同音歧义、1,905个有重复上下文。

| 失败词证据箱 | 总体词数 | 含义与限制 |
| --- | ---: | --- |
| acoustic_or_forced_path_weak | 5,039 | 局部参考词面equal但字符peak/argmax支持弱；仍可能混有路径/参考歧义 |
| text_mismatch_supported_not_proven | 1,883 | global/local均非纯equal且无附近greedy同词；不等于确认ASR错词 |
| representation_unsupported | 327 | 当前字母/撇号表示不支持，保持failed双null，不删除未知字符后假对齐 |
| editpath_or_repeat_ambiguous | 218 | global/local一致性或重复词位置存在歧义 |
| threshold_only_suspected | 153 | 仅geo失败，局部词面/近参考/稳定路径/greedy多项弱支持同时满足；不能据此推广降低默认门槛 |
| mixed_or_uncertain | 136 | 现有规则无法进一步区分 |
| position_unstable | 21 | 排除前述优先箱后，raw路径中点spread>.2s |

每场分别固定抽27/27/26/27个去重词，共107，覆盖9层失败/通过控制。分层样本有意过采样罕见机械触发，且global/local edit层由reference辅助；样本比例不能外推总体。样本含95失败、12通过控制，失败箱分别weak31、text-mismatch36、representation15、edit歧义2、threshold疑似4、位置不稳2、mixed5；没有删除坏或未定病例。

153是按冻结多项支持条件筛出的保守“门槛可疑”子集，不是实际门槛过严总人数，也不意味着其余失败都应拒绝。没有人工回听或标定，无法给出ASR、声学模型和门槛各自的真实因果占比。

## 声学自由解码旁证

同一 global emissions 的无目标 greedy CTC（无LM）用原 frozen scorer/normalizer 得到 errors 1,812/2,836/2,870/3,063；corpus `10,581 / 16,390 = 64.5576571%`，S6,085 / D4,322 / I174。Whisper 原协议仍 `6,238 / 16,390 = 38.0597926%`。这支持“当前对齐声学表示/自由解码在远场会议上较弱”的判断，但不是新ASR基线或官方benchmark，二者WER差不是时间误差或因果比例。greedy使用同一声学模型，不是独立真值。

## 固定门槛消融：放行不等于改善

全部在同一 v1 raw 路径上重评，未发布新词表。除对应消融项，其余原OOV/路径/时长/blank检查保留。匹配位置统计只适用于局部词面equal的token pairs，自动参考不是manual gold；重复词仍可能配错，不能称总体准确率。

| 固定诊断臂 | 通过数 | 新放行词 | 新词global/local均非equal | 新词位置不稳>.2s | 新词局部equal pairs <=.2s / >1s / >2s |
| --- | ---: | ---: | ---: | ---: | --- |
| 原v1 | 5,530 | 0 | 0 | 0 | — |
| 去geo | 6,758 | 1,228 | 159 | 57 | 953 / 16 / 9（共1,065 pairs） |
| geo=.20 | 6,753 | 1,223 | 157 | 56 | 950 / 16 / 9（共1,062） |
| 只去peak负控制 | 5,530 | 0 | 0 | 0 | — |
| 去原时长/blank门槛 | 5,551 | 21 | 2 | 8 | 6 / 1 / 0（共19） |
| 联合去geo+peak压力控制 | 12,663 | 7,133 | 1,802 | 1,048 | 4,275 / 289 / 175（共5,285） |

去geo的1,228词中有953个局部matched近参考，提示当前启发式可能拒绝部分可用候选；但同时放行159个双非equal、57个位置不稳词。联合压力臂虽得到95.16%放行率，仍混入大量词面不一致和远偏位置，不能当可用策略。当前没有人工标定集证明该如何校准门槛，未选择更优阈值或替换默认。

## 配对 reference-text 组件 oracle

预冻结 hash 选中 source windows a19/a31、b2/b44、c9/c15、d7/d41。相同缓存A valid-support emissions 的原ASR target逐诊断/CTC精确复现后，再使用参考文字作为私有组件干预；这不是正常推理输入，不改变ASR/公开结果。86个参考边界词排除于core比较。

core lexical-equal共370 pairs，62个与其它speaker参考区间正重叠：两臂均通过187，reference target新增通过2、损失4、两臂均失败177。两目标内唯一token且equal block>=3的context子集118，其中14有重叠；进一步non-overlap子集104：两臂均通过46、均失败58、新增/损失均0，只有2对的最小geo增加。

这8窗没有显示“修正邻近ASR targets即可普遍恢复失败词”的证据；它也不能证明全部失败由模型造成。参考文字本身可能有错误、排序的重叠语音未必适合单条单调CTC路径，non-overlap标签只排除该参考词与其它speaker的直接区间重叠，不能消除周围上下文污染。小样本oracle不外推总体或充当系统改善。

## 可回听的固定病例

每个规则箱从107词固定样本按 `(meeting_id,word_id)` 取首个用于下表展示，未手挑成功例。真实文字、完整字符分数、原始来源窗及raw/global/local参考±2s PCM在每场HTML；没有主观听音，以下不是人工确认结论。greedy支持表示同词区间与candidate扩展±.25s区间相交，不是中点误差<=.25s。

| 病例ID | 证据 | 保留的判断限制 |
| --- | --- | --- |
| a / asr-000633 | geo/peak .11757、argmax0；global/local equal，raw-ref中点差.04247s，路径spread .25s | 声学弱/强制路径，不能只据近参考认定真实准确 |
| a / asr-000261 | 仅geo .45080失败；argmax1、greedy支持、局部差.09753s、spread .01s | 门槛-only疑似，仍需人工校验 |
| a / asr-000078 | geo .24005，global/local双非equal，无greedy支持 | 词面不一致支持，不确认ASR错误 |
| a / asr-000927 | 仅geo .32763失败、词面equal、局部差.04747s；spread6.04s | 单一路径“看似近”掩盖位置不稳 |
| b / asr-000566 | 仅long-internal-blank，geo .99812、greedy支持、局部差.15753s、spread .18s | 高posterior也有时长/blank疑点，保留mixed |
| a / asr-000082 | global非equal/local equal；long blank及低peak/geo，spread .79s | edit路径歧义，不能强归ASR或模型 |
| a / asr-000926 | unsupported，无字符/时间 | 表示限制，保留原词failed双null |
| a / asr-001157 | passed控制，最低geo .63966、局部差.02747s、spread .01s；greedy无同词支持 | greedy不是判断真假的独立裁判 |

HTML相对ignored目录：`ES2011a.html` 至 `ES2011d.html`；每个sample和8个oracle都提供原音频/ASR/参考/逐字符分数。完整样本清单与所有总体词证据均保留，方便进一步人工回听。

## 验证与范围

新增24项原创测试，不用权重/GPU/AMI，覆盖概率不等式、重复字符跨blank、多个normalized-token owner、局部reference约束、分层去重、oracle边界/重叠/可重复选择、强A弱B真实target干预及原ASR不变、hash错误、取消/部分失败和HTML转义/精确PCM。相关alignment141通过；完整本地582通过、2既有Windows权限skip、2既有warnings（97.15秒）；47 infra、含报告的checker159 files、pip check与diff check通过。只增加显式诊断入口、测试、报告和README链接；未修改旧推理实现、门槛、模型、19schemas、HTTP/default service或历史证据。

根Agent独立完整回归也为582通过/2既有skip/2warnings（98.59秒）。独立审查逐帧重新聚合全部字符并从分数重算6套门槛，greedy文字/WER一致；另以editops指针遍历而非实现的opcodes重建所有global/local匹配与107词hash抽样。8个oracle窗两目标完整CTC/字符诊断与core/重叠标记全部精确复现，238个HTML链接PCM均与原录音精确slice相等。三份脱敏proof（`artifacts-and-gates.json`、`editops-and-sampling.json`、`oracles-and-pcm.json`）及原文件SHA完整绑定在summary的`independent_root_review`，没有真实转录或本机绝对路径。独立复现验证的是数值和材料一致性，仍没有人工听音或因果真值。
