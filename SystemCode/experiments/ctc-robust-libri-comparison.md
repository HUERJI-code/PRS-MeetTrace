# 当前 base 与 Robust-Libri 固定对照

Robust-Libri在相同ASR文字、CTC算法和质量门槛下增加了候选覆盖，也降低了greedy诊断WER；但来源窗偏离、部分尾部及候选损失并未同步改善。本轮结论是**保留默认v1，不把覆盖上升称为时间准确率提升或全面优于**。没有改阈值、训练、test访问、Whisper重跑、19 schemas或HTTP/default service；旧v1、A/B与失败审计的执行源码/identity/证据保持原样。

完整数字、所有正常摘要/独立proof及原文件SHA见[脱敏summary](ctc-robust-libri-comparison.summary.json)，复现入口与边界见[固定协议](meettrace_robust_alignment/README.md)。源码/lock/107病例ID列表在clean `a5cc26fd29fc7419e4d39fd30dd5d9178f570843`冻结，独立identity为`64914c5653847d4662549155ea4f6cc0093a9047b5af2ad581e63926978e0df7`；正式preflight/fixed/full/diagnose均记录该SHA与dirty=false，之后仅添加本报告/脱敏汇总和README入口。

## 固定模型与控制

唯一新模型为[Meta/Facebook Robust-Libri](https://huggingface.co/facebook/wav2vec2-large-robust-ft-libri-960h/tree/5d28473cc25ef7b338c9f731fe55626c4b082f58)，Apache-2.0，revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`。官方safetensors为1,261,938,632 bytes，SHA `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`；官方API元数据、模型卡和6个小文件的size/SHA均保留并独立核验。没有下载其它模型或新依赖。

24层/hidden1024，layer norm + stable layer norm；使用自己的字表和官方16k归一化processor，显式传入attention mask，不混用base字表/logits。实际424 tensors含`masked_spec_embed`，保留原官方配置、空inference overrides；strict loading四列表全空，无忽略/随机补权重。实际float32 CUDA:0/eager/eval/seed0/deterministic/TF32关闭；仍按RF400/stride320、26s core±2s声学窗及原全局CTC/冻结质量门槛执行。比较包含各模型的官方处理器差异，不能把效果单独归因某个预训练来源或架构因素。

所有13,307个Whisper原词的ID/text/order/ASR版本/revision1保持；failed双null，不补漏词。各模型posterior并未证明相互校准，同门槛只是本轮实验控制。Whisper仍为`6,238/16,390=38.0598% WER`；对齐模型变化不改善该WER。

## 固定病例：原窗Robust对旧B

复用上一轮107词（按旧v1参考辅助分层选出的95失败+12通过控制），只从已绑定样本提取meeting/word_id/source_index。正常推理没有解析旧样本reference/context正文或参考时间；目标完全是原native来源窗bounds+完整原ASR chunk文字。107词归属81个去重来源窗，分别20/20/21/20；先完整发布、独立核验再放行full，没有按病例效果调参或选模型。

这里base是**旧B原窗结果**，不是旧v1全局结果：选中词的旧B候选20，Robust原窗候选38；共同候选16、新增22、损失4、两者均失败65。实际base c24/d2重跑的全部157词、字符分数/时间/CTC精确复现旧B。此固定样本非随机总体抽样，且原窗协议不同于随后全场全局路径，不能外推全场coverage或准确率。

另看同107词在**全场Robust对旧v1**：共同候选11、新增24、损失1、两者均失败71（旧v1候选12，Robust全场35）。两种协议的转移不能混为同一次改善计数。所有107个好/坏/未定病例都保留，未人工回听。

## 四场dev：完整全局路径对旧v1

| 会议 | 原词数 | base候选 | Robust候选 | 新增 / 损失 | Robust来源窗完全无交集数 |
| --- | ---: | ---: | ---: | --- | ---: |
| ES2011a | 2,167 | 646 | 957 | 383 / 72 | 4 |
| ES2011b | 3,671 | 1,744 | 2,321 | 687 / 110 | 2 |
| ES2011c | 3,687 | 1,752 | 2,389 | 760 / 123 | 3 |
| ES2011d | 3,782 | 1,388 | 1,991 | 713 / 110 | 10 |
| 合计 | 13,307 | 5,530 | 7,658 | 2,543 / 415 | 19 |

覆盖由41.56%到57.55%，Robust失败仍5,649，共同候选5,115。非互斥失败触发low geometric为7,429→5,282，low peak为6,184→4,235，long internal blank为317→293，long word span为59→52，unsupported仍327；不能将触发数相加作因果比例或把不同模型置信度数值直接比较成正确率。

独立于reference的来源窗完全无交集由13增至19，最大偏离从12.1425s增至54.8975s；Robust d场也有30.5025s偏离。没有通过clamp/新增门槛删去这些不利产物。全局强制目标序列可能把重复/错误目标匹配到其它语音处；更高posterior不证明目标确在该处说出。

## 预测发布后才进行的参考时间诊断

以下均为lexical-equal token pairs上的**自动参考一致性**，参考时间来自上游forced alignment，不是人工gold。global/local edit path会误配重复词；local仅在正常预测结束后，用原ASR来源窗内参考中点过滤再匹配，未进入推理。候选subset受筛选偏差影响，不能称总体准确率。分位数从全部pair值实际pool计算。

| 匹配与模式 | 模型 | pairs | 中位 / P90秒 | <=.2s | >1s / >2s |
| --- | --- | ---: | --- | ---: | --- |
| global raw（含failed） | base | 10,701 | .03247 / .33747 | 9,098 | 400 / 252 |
| global raw（含failed） | Robust | 10,701 | .02747 / .27753 | 9,299 | 303 / 185 |
| local raw（含failed） | base | 10,778 | .03247 / .33253 | 9,180 | 404 / 241 |
| local raw（含failed） | Robust | 10,778 | .02747 / .27753 | 9,367 | 308 / 183 |
| global candidate | base | 5,267 | .02753 / .16253 | 4,821 | 59 / 32 |
| global candidate | Robust | 7,233 | .02247 / .17252 | 6,613 | 64 / 28 |
| local candidate | base | 5,300 | .02753 / .15753 | 4,863 | 55 / 24 |
| local candidate | Robust | 7,263 | .02247 / .16753 | 6,647 | 65 / 30 |

raw总体尾部计数下降，但极端raw global差仍从101.5675s到123.1575s；candidate global最大差89.2475s→54.3025s，local最大差19.6225s→80.5275s。整体candidate的>1s计数增加，local >2s也增加，不能只展示有利的global >2s下降。JSON中复用的历史`lexically_equal_candidate_token_pairs`字段，在`*_raw`外层下实际计raw pairs（包括failed），须按外层mode解释。

| candidate分组 | global pairs / <=.2s / >1s / >2s | local pairs / <=.2s / >1s / >2s |
| --- | --- | --- |
| common base | 4,926 / 4,521 / 49 / 25 | 4,950 / 4,551 / 48 / 22 |
| common Robust | 4,926 / 4,513 / 42 / 18 | 4,950 / 4,540 / 41 / 18 |
| 新增Robust | 2,307 / 2,100 / 22 / 10 | 2,313 / 2,107 / 24 / 12 |
| 丢失的base | 341 / 300 / 10 / 7 | 350 / 312 / 7 / 2 |

common的部分尾部减少，但<=.2s计数略减；415个丢失词中仍有300个global/312个local近参考pairs。新增2,543词中218在global和local均非equal，不等于人工确认ASR错误；93词的两模型raw中点变化>1s、65词>2s。新增候选的全部>1s matched tails均保存为私有JSON，未只保留改善例。

## 声学旁证与复核材料

同各自缓存global emissions和各自字表的无LM greedy decoder，使用同frozen ASR scorer：base `10,581/16,390=64.5577%`（S6,085/D4,322/I174），Robust `8,450/16,390=51.5558%`（S4,807/D3,336/I307）。这支持当前Robust声学表示/自由解码在该协议下较强，但两者都不是独立真值、新ASR基线或官方benchmark，WER差不是词时间误差，更不能抵消来源窗偏离等不利结果。

ignored `Dataset/runs/alignment/robust-libri-diagnostic-v1/ES2011a.html` 至 `ES2011d.html`完整展示107病例的base原窗/Robust原窗/base全场/Robust全场四路径、raw字符分数、ASR/greedy/reference上下文及原音频/matched reference±2s片段。385个复核PCM均逐字节对应原录音；尚无主观听音或人工准确率结论。真实词面、音频、emissions、诊断和失败材料只留Dataset，提交只含数字/hash及无词面病例ID。

正式证据目录为`robust-libri-preflight-v1`、`robust-libri-fixed-v1`、`robust-libri-full-dev-v1`、`robust-libri-diagnostic-v1`（均在`Dataset/runs/alignment/`），摘要SHA完整绑定summary。预检9.728s、固定窗28.258s、全场123.394s、诊断17.527s；全场PyTorch峰值allocated 1,892,863,488 bytes、reserved 2,436,890,624 bytes。仅记录本机实际值，不作跨协议/同时任务性能比较。

## 实际验证与交付边界

新增32项原创测试，不用真实权重/GPU/AMI：fake processor/model实际经过Runtime.emissions证明mask传入与独立字表；RF短窗/精确PCM与offset/OOV双null/原词身份；strict loading四空；selected摘要逐ID/source/state重建；空/重复/错误base controls及native/model/source/混跑绑定拒绝；不完整fixed时full不加载Runtime；reference后置屏障；取消无成功摘要、下载校验/缓存/拒绝pickle。相关对齐/审计173通过；根Agent独立全回归614通过、2既有Windows skip、2既有warnings（91.51s），47 infra/checker/pip/diff通过。

根Agent另独立核验7模型文件及header、81原PCM/107病例和base controls、全四场13,307词/52,161字符/314,673帧Viterbi与直接概率/gate/原轴，并以独立editops重建所有global/local raw/candidate common/new/lost指标和两模型greedy/Whisper WER。GPU抽检预先固定c53（26.064s尾窗）和d2：45词24候选与43词13候选全部公开/字符/CTC精确复现；hook证实4次完整F32 CUDA attention mask，短尾ownership正确。5份safe proof及其SHA完整绑定summary，验证的是可复现性，不是人工时间准确率。
