# Robust 原来源窗对照与19例全局偏移审计

原来源窗约束阻止了候选跨越已知 ASR 输入来源，但带来候选损失，未证明整体时间准确率提升。**保留原默认服务；本轮仅提供显式可选实验入口。** 这轮证据足以结束 CTC 对照，后续转向上游 Whisper 微调：重复/错误目标无法靠辅助对齐恢复，本轮不继续搜索模型或降低质量门槛。微调尚未启动，待本阶段 PR/CI 合并后另行实施。

全部正常摘要、19逐例安全证据和6份独立proof及原文件SHA见[脱敏汇总](ctc-native-source-robust.summary.json)，复现见[独立入口](meettrace_source_alignment/README.md)。19三元ID先在clean `51fee3050601e87f9cbded9048996ecbd5edfa4b`冻结；执行源码/协议/125病例ID/原创测试最终在clean `f7b610565650581e0ccc2cdb4f3147e706123464`冻结，identity `1b6a116338781b4f2682c0e9ec6f1c8e7c080c2cd77b2e72715ad29e142ec682`。正式audit19/fixed/full/diagnose均为同一SHA且dirty=false；运行中未改执行源码。

未改原 Whisper 文本、CTC、门槛、19 schemas、HTTP、默认服务及旧v1/A-B/audit/Robust执行源码/identity/证据；未访问test、训练、下载模型或依赖、重跑Whisper。原ASR仍 `6238/16390=38.0598% WER`，13307个原词ID/text/order/ASR version/revision1完整保留，failed双null，不插补漏词。

## 19例审计：先证据，后策略

全部19例在旧Robust global发布后、按全部无交集候选固定，未挑选改善病例。A等级是可机械证实的来源边界/路径/精确PCM事实；B等级是ASR结构、自动reference或同模型greedy的支持；C等级是未确定的因果/实例解释。解释可多因，不能把B/C说成人工确认的ASR错词或时间真值。未主观回听。

距离分级 <=.1s有4例，(.1,1]s有6例，(1,5]s有3例，(5,30]s有3例，>30s有3例。它们不是同一级严重错误。放置处整词greedy支持8例、仅子串9例、两者均无2例；greedy来自同一模型，不是独立真值。短词可在其它词内部获得足够字符posterior，local lexical-equal也可能匹配错误的重复实例。

最大54.897531s例为ES2011a/asr-000404，原来源8=[240,270)，旧候选[185.08246875,185.10246875)。该来源144目标中，一个10词单元连续重复14次（140词）；自动reference该窗仅13个lexical事件，同模型greedy仅9词。原source全部raw目标跨度183.54247–279.56247；连续越源raw链为asr-000388–000484，共97词，仅2词过门槛（含asr-000422，越源47.217531s）。同链base放在200.70247–228.78247且0词通过。这支持“目标重复过生成+全局强制路径挤压+短字符偶然通过”的混合解释，而非固定offset/index常数错误；不是人工听音定论。asr-000404的local equal对仍相差80.52753s，直接说明局部equal不保证实例正确。完整来源目标/raw失败链、两模型路径、来源/放置/整条来源目标链的reference与greedy上下文、57原PCM和19HTML均保留。

以下每例的无交集均为A等级事实，原因栏均为B/C支持解释；gap为旧候选到来源窗的最近距离，不是人工时间误差。

| 会议 / 词ID | 来源窗 | gap秒 | 支持性解释（可混合/未定） | 新原窗结果 |
| --- | ---: | ---: | --- | --- |
| 2011a / asr-000404 | 8 | 54.89753 | 重复目标/全局挤压支持；短字符可落入其它词内部，实例未确认 | failed / 双null |
| 2011a / asr-000422 | 8 | 47.21753 | 同一重复链；global/local均insert，整词greedy不支持 | failed / 双null |
| 2011a / asr-001015 | 22 | 0.23753 | 放置处整词greedy/参考支持；边界截断/实例未定 | failed / 双null |
| 2011a / asr-001016 | 22 | 0.01753 | 放置处整词greedy/参考支持；边界截断/实例未定 | failed / 双null |
| 2011b / asr-002040 | 34 | 0.63753 | 放置处仅子串支持；短词/边界混合 | failed / 双null |
| 2011b / asr-002770 | 43 | 0.85753 | 两处词面支持；新匹配更近，但重复实例未定 | candidate [1291.82247,1292.14247) |
| 2011c / asr-001073 | 19 | 4.52247 | 子串/重复实例/全局位置混合，未人工确认 | candidate [599.38247,599.40247) |
| 2011c / asr-001455 | 25 | 0.03753 | 放置处整词/边界支持；原窗拒绝的代价 | failed / 双null |
| 2011c / asr-001875 | 29 | 0.00247 | 极小边界偏离且整词支持；原窗拒绝的代价 | failed / 双null |
| 2011d / asr-000846 | 15 | 0.04247 | 仅子串；短词/边界混合 | failed / 双null |
| 2011d / asr-001019 | 20 | 0.59753 | 2词raw链且仅子串；边界/错词未定 | failed / 双null |
| 2011d / asr-001159 | 26 | 3.68247 | 原窗候选可复现；全局重复实例/位置未定 | candidate [806.38247,806.48247) |
| 2011d / asr-001322 | 29 | 24.88247 | 18词raw漂移链；ASR/重复实例混合 | failed / 双null |
| 2011d / asr-001327 | 29 | 30.50247 | 同18词raw链且无整词greedy支持；原因未定 | failed / 双null |
| 2011d / asr-001404 | 32 | 0.62247 | 相邻raw链与词面/editpath歧义；混合 | candidate [985.04247,985.12247) |
| 2011d / asr-001407 | 32 | 9.44247 | 同链放置处整词支持，但词面不能证明该实例 | failed / 双null |
| 2011d / asr-001412 | 32 | 18.54247 | 7词raw链且仅子串；ASR/重复实例未定 | candidate [988.38247,988.42247) |
| 2011d / asr-002346 | 44 | 0.40247 | 整词greedy且双equal；边界/重复实例未定 | candidate [1349.82247,1349.84247) |
| 2011d / asr-003379 | 59 | 1.30247 | 8词raw链且仅子串；ASR/重复实例未定 | failed / 双null |

## 唯一固定策略与固定病例控制

复用原Robust Runtime、官方processor/字表及原CTC/candidates，逐原native30秒真实PCM裁片+完整原ASR窗文字独立对齐，再按16k样本偏移恢复。RF400/stride320 valid网格，仍26s core±2s声学窗；不padding/stretch/clamp/fallback，不加source质量门槛或调posterior。该策略同时改变全局目标搜索域与声学裁片/归一化上下文，本轮不能将效果单独归因DP约束。

仍为已缓存 `facebook/wav2vec2-large-robust-ft-libri-960h@5d28473cc25ef7b338c9f731fe55626c4b082f58`，Apache-2.0，safetensors 1,261,938,632bytes，SHA `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`；空推理overrides，strict四列表全空，float32 CUDA/eager/eval/deterministic/TF32关闭，完整attention mask。模型/官方来源锁沿用[前次记录](ctc-robust-libri-comparison.md)，未新增权重。

固定病例是原107（旧v1参考辅助分层95失败+12通过控制）与19例并集，125词/86去重原窗。正常推理只取meeting/wordID/source_index及原native bounds/text，不解析样本或审计reference正文/时间。所有旧81个Robust来源窗的公开词、字符及CTC score/resources机械精确复现；仅version独立。固定阶段125词：共同候选39、新增5、丢失14、均失败67；原107为33/5/2/67，19为6保留候选/13失败。该样本非总体随机样本，不能外推覆盖率。全部发布、自校验并主审独立核验后才运行full。

## 四场完整dev与全部代价

| 会议 | 原词数 | 旧global候选 | source候选 | 共同 | 新增 / 丢失 |
| --- | ---: | ---: | ---: | ---: | --- |
| ES2011a | 2,167 | 957 | 940 | 847 | 93 / 110 |
| ES2011b | 3,671 | 2,321 | 2,314 | 2,204 | 110 / 117 |
| ES2011c | 3,687 | 2,389 | 2,391 | 2,257 | 134 / 132 |
| ES2011d | 3,782 | 1,991 | 1,963 | 1,827 | 136 / 164 |
| 合计 | 13,307 | 7,658 | 7,608 | 7,135 | 473 / 523 |

coverage由57.5487%降至57.1729%，失败5,699；不是提高覆盖率的结果。旧19来源窗完全无交集变为0是**输入裁窗的构造性质，不能作准确率证据**；6个原越源词仍为原窗候选也不自动证明实例正确。nonexclusive低geo触发5282→5342、lowpeak4235→4304、long blank293→267、long span52→50、unsupported仍327；这些是机械触发，可重叠，不是原因占比。

a404/a422均低peak+geo失败双null；边界a1015/a1016也因同门槛失败，原global matched参考差仅0.03747/0.00753秒，必须保留为参考近候选损失。b2770保留候选但从[1288.66247,1289.14247)移到[1291.82247,1292.14247)，global/local editpath一致性均从3.04253s变为0.03747s；旧放置处仍有另一相同词面/reference/greedy支持，存在重复实例歧义，不能称已人工证实的改善或错词。

## 后置自动reference一致性与尾部

只有fixed/full所有预测发布并校验后才读reference正文；local匹配按原窗内参考中点筛选，仅诊断。参考时间来自自动forced alignment，并非人工gold；global/local editpath重复词可能错配，AMI重叠语音也限制单调路径解释。分位数实际pool所有pair值。raw含被门槛拒绝的路径，candidate是选中subset；以下均不能称整个系统时间准确率。

| 匹配/模式 | 目标路径 | pairs | 中位/P90秒 | <=.2s | >1s / >2s | 最大秒 |
| --- | --- | ---: | --- | ---: | --- | ---: |
| global raw | global | 10,701 | 0.02747 / 0.27753 | 9,299 | 303 / 185 | 123.15747 |
| global raw | source | 10,701 | 0.02747 / 0.26747 | 9,339 | 253 / 134 | 97.11747 |
| native-local raw | global | 10,778 | 0.02747 / 0.27753 | 9,367 | 308 / 183 | 80.52753 |
| native-local raw | source | 10,778 | 0.02253 / 0.25753 | 9,443 | 228 / 96 | 26.78253 |
| global candidate | global | 7,233 | 0.02247 / 0.17252 | 6,613 | 64 / 28 | 54.30247 |
| global candidate | source | 7,198 | 0.02247 / 0.16753 | 6,589 | 52 / 21 | 89.22747 |
| native-local candidate | global | 7,263 | 0.02247 / 0.16753 | 6,647 | 65 / 30 | 80.52753 |
| native-local candidate | source | 7,241 | 0.02247 / 0.16253 | 6,641 | 47 / 14 | 24.03253 |

共同候选的global matched >1/>2为51/22→47/17；local为52/23→46/14。新473词中global403 matched pairs有357<=.2、5>1、4>2；local409中367<=.2、1>1、0>2。丢失523词中global438对有383<=.2、13>1、6>2；local431对有376<=.2、13>1、7>2，存在大量参考近候选损失。新增词global/local均不equal共62，丢失中共75；不equal不是人工确认ASR错词，也不能只用新增匹配subset宣称总体变好。

global新候选最大参考差89.22747s，高于旧候选54.30247s；local新候选最大1.09747s，且整体source candidate local最大仍24.03253s。来源约束不会消除重复目标/参考editpath歧义；所有1884条global/local×overall/common/new/lost×raw/candidate的>1秒尾部记录完整保留（分组/模式有重复记录，不是1884个独立词），未只展示改善病例。每会议与所有分组的完整raw/candidate、overlap、<=1s及时间变化均见脱敏汇总。

同模型无目标greedy诊断WER：global8450/16390=51.5558%，source8580/16390=52.3490%（S4986/D3279/I315）。这是当前裁窗/拼窗协议、无LM诊断decoder，不是新ASR基线或官方benchmark，也不是时间误差。其变化与coverage/一致性均不能转成因果准确率比例。原Whisper WER完全不变。

所有125病例（含19全状态、好/坏/未定、失败/丢失）保留于ignored `Dataset/runs/alignment/robust-source-diagnostic-v1/`，4HTML、320份精确原PCM，连同audit19的19HTML/57PCM可供本地复核；未声称人工听音。正常来源窗音频/逐字符/发射缓存及真实文本均仅留Dataset。

## 验证、独立复验与下一步

20项新增原创PCM/logits/stub测试覆盖真实source_prediction→多窗join、empty/OOV/重复词/399与400样本RF边界、精确offset、身份/控制篡改、摘要与emissions混跑、取消/无成功标记、full加载前fixed屏障、reference后置和可复现审计。主审完整回归634 passed、2既有Windows skip、2既有warnings，98.53s；47infra/pip/diff检查通过；冻结代码checker188文件，报告加入后190文件通过。

主审从原PCM和cached emissions独立复算全部212窗/314465帧/52161字符的Viterbi/直接概率/门槛/offset与四场join；预固定a8/b43实际GPU的全部词/字符/CTC精确，F32/完整mask/strict四空通过；另一editops实现核验全部诊断、1884尾部、125病例与320PCM/两个greedyWER。六份proof安全内容已完整嵌入汇总：

| proof | 原文件SHA256 |
| --- | --- |
| cuda-spotchecks.json | `ca73a348475cdaec7d3c39d755fcd144af59c7fa4095e4cf691295b91aef4dc5` |
| diagnostic-reference-checks.json | `209c5484a8ebf787476558f54e9fe2a82469803c056d79981ea59561c369b3d0` |
| fixed-pcm-paths-gates.json | `2161b1ca2e37d6ee65eeec0c4d9bf5295232f7fcc8ef90098e3245bb21d47112` |
| formal-19-rebuild.json | `1cc7227e08f5d5fdfc4dbd6d7e95124a1beb6d61e7ba802157997cc76ee7efe9` |
| full-pcm-paths-gates.json | `54eb4ff90732aeaef09c7fe0b37c3ae418af9340b8a4229541d30fecc2b84a8d` |
| initial-19-evidence.json | `b2f20f209ebcd086b8162ab3c77b9d20a7d5577fdfa740ad0e06ea3600012cfc` |

正式audit/fixed/full/diagnose的wall时间分别15.30/40.21/73.28/47.61秒，fixed/full模型加载5.92/5.14秒；环境、实际显存峰值与逐窗耗时保留原摘要，不作跨任务性能结论。探索v1/v2失败/v3文件不覆盖，hash仅作归档；缺失探索不阻止正式输入，正式历史摘要/模型/native/源码仍严格绑定。

本轮提供一个有明确代价的可选来源窗策略：已知来源的严重跨源global路径可保守拒绝，但ASR重复过生成、声学弱和边界/实例歧义仍存在。它不支持放宽门槛制造高覆盖或自动替换默认。主审据此决定不再追加CTC模型/阈值轮次，先完成本阶段合并，再进入Whisper微调以处理上游文本错误；训练效果仍需另行受控验证。
