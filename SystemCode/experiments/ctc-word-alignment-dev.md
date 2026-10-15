# A 第9步：冻结 native ASR 的 CTC 词时间候选

2026-10-15，使用固定 Wav2Vec2 CTC 声学模型，将既有38.0598% WER的 native-timestamp-seek-v1 原始识别词做时间对齐。完整四场dev保留13307个Recognition词对象，5530个得到通过冻结heuristic的候选时间，7777个明确failed/双null。此结果没有改善WER，不等于词边界准确率；CTC强制给定错误文本存在错配，候选需复核。

## 输入、实现与复现

模型/许可、标准CTC算法、精确PCM/RF时间映射、失败门槛、资源和对接见[对齐README](../models/alignment/README.md)。固定模型facebook/wav2vec2-base-960h@3753a16ee0fc3ab174ea2fb3396135ae148440a6，Apache2.0；safetensors SHA45cdc96b933cc12e80265ae18fd251e00bdcb2ed15ee2b32b226d368eb6dab0b。无新依赖、无torchaudio/WhisperX，保留现有Whisper/环境。torch2.10.0+cu128、Transformers4.57.6、safetensors0.7.0、NumPy2.3.4，RTX5090，float32 CUDA/eager；CPU Ryzen9800X3D、32GB。

正式实验前冻结实现/测试/说明于 `a9132a5712fe23b8c58d7ccaa17e85adb3a7989d`，working_tree_dirty=false；运行中不改执行源码或文档，结束后逐一复核source SHA相等。alignment identity为 `80383f59b19d5f72880cb87d5f84c998b0586e28282106468ee17085e61d69cc`，完整脱敏原summary及hash在[机器报告](ctc-word-alignment-dev.summary.json)。原始产物为ignored `Dataset/runs/alignment/native-full-dev-v1/`，summary文件SHA `cf63aad0481688423ef1938a2f7ec1365c865d3fa0529629581edfba56b53928`。

```powershell
.venv/Scripts/python.exe SystemCode/models/alignment/run.py download
.venv/Scripts/python.exe SystemCode/models/alignment/run.py smoke --output Dataset/runs/alignment/new-smoke
.venv/Scripts/python.exe SystemCode/models/alignment/run.py dev --output Dataset/runs/alignment/new-full-dev
```

复用 `Dataset/runs/asr/dev-native-timestamp-seek-v1/` 的四份冻结prediction，不重跑ASR。先严绑定已提交native_full_dev报告、原summary、manifest、config/model、audio/reference索引metadata及各prediction canonical SHA和完整PCM；执行阶段只收原音频/Recognition，所有WordTimeline发布后才允许另读reference作诊断。本runner未读reference正文、oracle VAD、词时间、speaker数或native粗segment时间。

原ASR protocol/config SHA `e2e0677b26d243e0f8d30b5ec271b2e735a7e8cd65b9581b92a7a0a803d63332`、legacy SHA `b9a6f26cf02e6673818feea99f76e17ad44722a4fcc9d2914ee57531bcde26e7`，Whisper small revision973afd24965f72e36ca33b3055d56a652f456b4d不变。原212个无重叠30秒ASR窗是识别来源；本次26秒core+左右2秒context共244个声学窗，不重新解码Whisper。ID使用adapter原text.split()，所以13307个词对象与WER normalizer的13350个hypothesis tokens不同。归一化计分原6238/16390错误、S2062/D3608/I568保持，WER=38.0597925564%。

## 全四场dev结果

| Meeting | 原音频秒 | Recognition词 | aligned候选 | failed | 声学窗 | 对齐秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ES2011a | 1113.845375 | 2167 | 646 | 1521 | 43 | 10.389 |
| ES2011b | 1581.269375 | 3671 | 1744 | 1927 | 61 | 23.988 |
| ES2011c | 1616.064 | 3687 | 1752 | 1935 | 63 | 25.262 |
| ES2011d | 1982.325375 | 3782 | 1388 | 2394 | 77 | 28.819 |
| Total | 6293.504125 | 13307 | 5530 | 7777 | 244 | — |

wall93.262秒、载入3.650秒。逐场时间含音频校验后声学推理、float64全局DP/回溯/质量检查与末尾hash，首场含首次CUDA forward开销；wall还含binding/载入/文件发布，不能当作完整系统实时因子。最大场约3.498e9 frame-state cells，估算DP workspace75950536bytes；未宣称硬进程内存上限。

四份公开WordTimeline再次通过schema验证与canonical hash核对，原字词ID/文本/顺序/ASR model_version与目标revision=1均保持，时间处于原轴，failed均双null且有私有原因。逐场timeline/word-identity/audio/prediction/模型/源码hash均在机器报告，真实文字和权重不提交。

失败原因可重叠：低character posterior7429、低peak6184、词内长blank317、长word span59、unsupported整词327。词级门槛在正式运行前冻结；高失败率如实保留，不为提高覆盖率降阈值或插补时间。数字等OOV在d场282词，整体unsupported327；词仍保留，不截掉未知部分冒充对齐。

独立于reference的来源窗审查发现13个候选与其native输入音频窗完全无交集：a场3个、最大0.23753125秒；b场0；c场8个、最大12.14246875秒；d场2个、最大0.80246875秒。这证明posterior/短span门槛不足以保证全局位置，重复词可能落到其它语音；保留原候选及私有详细ID/距离，不移动时间或隐去异常。其它来源窗内候选同样未经人工边界验证。

## 正式冻结前验证与失败证据

audit-v8已声明10个困难/低D控制窗的ID只用于参考辅助选择；执行仅原30秒PCM+该窗native文本。`native-dev-smoke-v3` 共740原词、346候选、394failed，wall16.296秒。全部clip实际字节等于原录音slice，词ID与文本保留，public时间=private裁片候选+精确原sample offset；HTML提供可回听控件，未进行主观听音。这是裁片诊断，与全录音全局路径不同，不能推断corpus准确率。

首次smoke-v1因官方权重缺少训练用masked_spec_embed被严格loader拒绝；Transformers默认config会随机创建它。正式冻结前显式关闭训练masking三个flags，纳入POLICY/identity/effective配置，使loading_info四项全空。同一eval模型、真实1秒PCM、未传mask indices，原训练flags与关闭后logits逐值完全一致，max_abs_diff=0.0，见机器报告。未忽略missing keys或添加随机推理参数。

smoke-v2遇Windows sandbox拒绝hard-link结果发布，仅留首clip。v1/v2同权限也阻止best-effort failure.json，均没有summary，不当作成功。以授权本机权限运行的v3成功。另用外部wrapper在真实CUDA首声学窗后触发Context停止，`native-dev-real-cancel-v1/failure.json`记录cancelled/Cancelled/no_summary_published=true，无words/summary；不把硬杀当协作取消。

新增85项原创离线PCM/logits/stub测试及独立路径枚举oracle，完整本地526passed/2既有Windows链接权限skip；47项infra、repository checker、pip check通过。CI不下载AMI或模型、不用GPU；PR远程结果单独核验。

## 发布后的独立审查诊断

主Agent在所有WordTimeline发布后独立核验全部字词/音频/时间/质量门槛/hash，再读取reference正文做诊断，另重评分确认6238/16390错误、WER仍38.0598%。审查原文件 `Dataset/runs/alignment/native-full-dev-review-v1/summary.json` SHA `378c50e99a6da73f9695ace4a3f3c1588f8f85bf24a2e0b0a448899779c82cc3`，脱敏数字完整保留机器报告；这些信息没有提供给对齐模型，也未用于调整门槛。

以下只比较全局最短编辑路径中词面相同、且预测有候选时间的归一化计分token pairs。它是经过筛选的子集，重复词/重叠语音可使编辑路径匹配平移；一个Recognition词也可能产生多个计分token。参考时间来自上游自动forced alignment，非人工边界ground truth，因此不能称作词时间准确率或代表全部13307词。表中是候选/参考区间中点差绝对值：

| Meeting | 词面相同候选token pairs | 中位差秒 | P90差秒 | 差<=0.2秒 | 差<=1秒 | 区间正交集 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ES2011a | 598 | 0.032469 | 0.164031 | 548 | 592 | 572 |
| ES2011b | 1684 | 0.027469 | 0.142531 | 1561 | 1677 | 1629 |
| ES2011c | 1708 | 0.027469 | 0.182531 | 1548 | 1676 | 1631 |
| ES2011d | 1277 | 0.032469 | 0.174531 | 1164 | 1263 | 1237 |
| Count sum | 5267 | — | — | 4821 | 5208 | 5069 |

不从各场分位数推导corpus中位数/P90。零时长参考pair为0；这些局部一致性数字不消除前述13个来源窗偏离或高失败率。

主Agent另亲自GPU重跑ES2011c-c024、ES2011d-c002，分别114/43原词、70/10候选；全部候选/failed/public时间及完整字符诊断精确复现。它还独立确认eval训练flags切换logits逐值相等、maxdiff=0、strict loading_info四项为空。证据 `cuda_spotchecks.json` SHA `65e3eb0e9bb215ae49cbe6ba7bf28c5a4acecd44faebdd3328c93c5acd3f8408` 绑定于机器报告。

主Agent独立完整回归526passed/2既有Windows权限skip、2既有warnings，85.88秒；47infra、checker138files、pip check及diff --check通过。执行源码保持正式冻结a9132a5版本，后续提交仅文档/脱敏数字汇总。

## 对接边界

`aligned`是通过声学heuristic的候选，不是准确边界承诺；下游B的归属/合并必须保留失败与复核语义。本步未实现真实VAD、speaker、merge、LLM、训练、测试集评分或HTTP完整模型生命周期，19公共schema/config形状保持。参考词时间本身来自上游自动forced alignment，不是人工ground truth；任何后续参考时间比较都仅为诊断，不能用于推理或反向调这次冻结策略。
