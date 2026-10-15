# 固定ASR来源窗对齐：A/B开发集对照

2026-10-15，在相同Whisper预测、Wav2Vec2权重、归一化及全部声学质量门槛下完成四场dev对照。**结果不支持“来源窗约束提高候选覆盖率”的假设**：旧v1有5530/13307候选，A有5500，B有5479。匹配参考子集的部分长尾减少，但存在好候选损失及新增长尾，不能据此声称总体词时间更准确，不自动替换默认v1。

## 冻结与隔离

执行代码/协议在clean提交 `b03eeb14b660dfbd86c936c0dfd08a39f29ac6f8` 冻结；两次正式命令均working_tree_dirty=false，结束后source SHA逐项相等。experiment identity `cec29151a6e85691da9d6ec83a4eb81ccd53f905049b66e4cee1c3a448b9c7fd`，绑定原v1 identity、来源窗协议、模型/输入绑定和执行源码。旧ASR、公共19 schema、CTC/runtime/POLICY/model lock、HTTP/default service及所有旧证据不变；无Whisper重跑、新模型/依赖下载、训练或test评分。

固定native-timestamp-seek-v1 config SHA `e2e0677b26d243e0f8d30b5ec271b2e735a7e8cd65b9581b92a7a0a803d63332`，保留全部13307个原text.split()词ID/文字/顺序/ASR版本；CTC仍用固定facebook/wav2vec2-base-960h@3753a16ee0fc3ab174ea2fb3396135ae148440a6、Apache2.0、原float32 CUDA/eager环境。每字符posterior>=.50、peak>=.20、占用<=.50s、词span<=2s、内部blank<=.30s等既有门槛全部保持。模型、完整方法与边界见[原v1说明](../models/alignment/README.md)、[实验协议](../models/alignment/WINDOW_COMPARISON.md)。

```powershell
.venv/Scripts/python.exe SystemCode/models/alignment/run_window_comparison.py infer --output Dataset/runs/alignment/new-source-window-predictions
.venv/Scripts/python.exe SystemCode/models/alignment/run_window_comparison.py diagnose --run Dataset/runs/alignment/new-source-window-predictions --output Dataset/runs/alignment/new-source-window-diagnostic
```

原始预测在ignored `Dataset/runs/alignment/native-source-window-ab-v1/`，prediction-summary文件SHA `9fe52bd26fefab1183fecbe4217a7750f135170dd18717bd7c280c27f531118e`。全部A/B WordTimeline先成功发布，infer未读reference正文；之后独立diagnose才打开dev reference，原始诊断在同级 `native-source-window-ab-v1-diagnostic/`，diagnostic-summary SHA `9224f5aa3a2d2757263048fdb15232c07cdce9b9f1cb08a12fd985fa43355a7a`。两份完整脱敏summary、逐artifact/source/model/input hash及程序聚合在[机器报告](ctc-source-window-comparison.summary.json)。

## 两臂及合法帧网格

A复用与v1完全相同Runtime/音频窗策略产生的全局emissions。每场先重做global CTC，公开WordTimeline、全部字符诊断与CTC score/resource逐值完全复现冻结v1，四场控制均通过；再独立对齐各原ASR窗的词。选择RF完整在窗内的帧：`start+199.5+j*320`，`j<max(0,(end-start-400)//320+1)`。B用212个原ASR窗精确PCM裁片调用原Runtime/service，随后加整数sample offset还原原轴；30秒crop内部仍按原26秒core/左右2秒context执行，真实新增421个声学窗。A/B局部合法中心网格相同，A仅收窄DP范围（含下述合法支持丢帧），B同时改变声学processor输入/上下文。

| Meeting | 全局帧 | 合法局部帧 | 跨边界RF丢弃帧 |
| --- | ---: | ---: | ---: |
| ES2011a | 55692 | 55655 | 37 |
| ES2011b | 79063 | 79011 | 52 |
| ES2011c | 80802 | 80749 | 53 |
| ES2011d | 99116 | 99050 | 66 |
| Total dropped | — | — | 208 |

每一丢弃帧的原index/center/RF support/boundary都保留，无重复、padding、时间拉伸、跨窗clamp或新source质量gate。短尾样本数61526/340310/417024/37206均保留。两臂来源窗外候选为0是搜索域施加的结果，**不是准确率证据**。

## 候选覆盖、转换与时间变化

| Meeting | 原词数 | v1候选 | A候选/失败 | B候选/失败 |
| --- | ---: | ---: | ---: | ---: |
| ES2011a | 2167 | 646 | 641 / 1526 | 662 / 1505 |
| ES2011b | 3671 | 1744 | 1732 / 1939 | 1712 / 1959 |
| ES2011c | 3687 | 1752 | 1753 / 1934 | 1739 / 1948 |
| ES2011d | 3782 | 1388 | 1374 / 2408 | 1366 / 2416 |
| Total | 13307 | 5530 | 5500 / 7807 | 5479 / 7828 |

覆盖率v1/A/B分别41.5571%/41.3316%/41.1738%。A相对v1共同5466、新增34、丢失64；B共同4964、新增515、丢失566。A共同候选5456个起止精确不变；B为3745。按原pair值pool的共同候选中点绝对变化P90：A约1.14e-13s（浮点消去噪声），B0.010s；max均13.95s。A有7个变化>1s、5个>2s；B有12个>1s、7个>2s。变化本身不表明变好，全部起/止/中点分布和permeeting值在机器报告。

失败原因可重叠：A低posterior7459、低peak6227、长blank296、长span56、unsupported327；B依次7481/6265/302/64/327。unsupported原词仍完整保留，不删未知部分冒充成功。infer wall130.244s，含全局强控制、声学缓存/裁片/两臂输出，且与独立CPU回归并行；不作性能提升比较。

## 发布后参考时间一致性诊断

只对全局最短编辑路径里词面相同、且当前有候选时间的归一化token pairs计算参考区间中点差绝对值。重复词/重叠语音的editpath可能匹配到另一处参考；参考时间本身来自上游自动forced alignment，**不是人工gold**。以下各臂集合也因候选保留不同而不同，不能当整体时间准确率。全部总体quantile由原pair值pool，未平均场内quantile；原WER重评分仍6238/16390=38.0598%，S2062/D3608/I568不变。

| 词面匹配候选子集 | Pair数 | 中位差s | P90差s | <=.2s | <=1s | >1s | >2s | 正区间相交 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | 5267 | .027531 | .162531 | 4821 | 5208 | 59 | 32 | 5069 |
| A | 5243 | .027531 | .162531 | 4802 | 5191 | 52 | 24 | 5050 |
| B | 5223 | .027531 | .162531 | 4786 | 5175 | 48 | 22 | 5033 |

三者最大匹配中点差均89.24746875s，没有因来源约束消失；它可能来自词面重复的参考配对歧义，不能直接称真实时间误差。零时长参考pair均0。相同候选分组如下，lost只列v1原时间，不伪造新时间：

| 分组 | Pair数 | P90差s | <=.2s | >1s | >2s |
| --- | ---: | ---: | ---: | ---: | ---: |
| A共同，在v1 | 5216 | .162531 | 4780 | 52 | 25 |
| A共同，在A | 5216 | .157531 | 4783 | 49 | 21 |
| A新增，在A | 27 | 2.656531 | 19 | 3 | 3 |
| A丢失，在v1 | 51 | 9.672469 | 41 | 7 | 7 |
| B共同，在v1 | 4766 | .157531 | 4376 | 47 | 22 |
| B共同，在B | 4766 | .157531 | 4383 | 42 | 17 |
| B新增，在B | 457 | .259531 | 403 | 6 | 5 |
| B丢失，在v1 | 501 | .222531 | 445 | 12 | 10 |

B新增515原词里有457个matched pairs，其中403<=.2s、451<=1s；但丢失566原词中的501pairs已有445<=.2s、489<=1s，存在好候选损失。A新增27matched pairs还引入3个>2s尾部。共同组的一些长差减少、另一些候选直接退出，不能只报告总尾部下降。permeeting、all/common/new/lost完整count/median/P90/max/overlap/阈值值均保留机器报告。

## 系统复核样本与验证

本地复核页 `Dataset/runs/alignment/native-source-window-ab-v1-diagnostic/index.html` 共39个来源窗，固定包含旧13个source-disjoint词的全部所在窗、旧10个smoke窗，并系统合并所有新/变差>1s参考中点差、所有v1/A/B>2s尾部所在窗；不是挑选只改善样本。每行显示原ASR ID/文字及v1/A/B时间/failed、词面匹配自动参考；另含原窗音频、局部参考文本和远处匹配reference的原音频上下文。全部>1s条目私有tail-cases.json含v1/A/B的59/52/48条。HTML SHA `c08df8658784f4514f00fbf8e3846c22cf5c438fcae4a7e358c0c0e8e55738b0`。未进行主观听音，需人回听来区分预测错误、自动参考误差或editpath配错。

32项新增原创PCM/logits/stub测试及85项不变v1测试117passed；主Agent独立全回归558passed/2既有Windows权限skip/2既有warnings，94.15s。47infra、checker145files、pip check、diff检查通过。其独立RF布尔oracle已复验全部212个窗与208个丢帧；全部B裁片与原PCM逐字节一致，全部A按独立RF筛选重跑原CTC逐值复现完整字符诊断/每窗score/resource，全部词身份/原轴/双null/门槛/hash与opcode/group/pool统计均独立核对。独立proof与后续GPU复现的绑定见机器报告。

主Agent实际RTX5090重跑B的ES2011c-c024与ES2011d-c002，分别114/43词、70/10候选；全部公开状态/原轴时间/字符诊断/CTC score/resource精确相同，strict loading四项全空。独立proof目录为ignored `native-source-window-ab-v1-independent-review`：artifacts SHA `5f32e29bea250c97b6f2fc3c092e80e476f99934b04d06c7855764c13da9a9f0`，cuda-spotchecks SHA `08f55e9f8ee81361b6aa103ab0173d509481979c9690facdaf2d3dfb8bb1a28d`，reference-checks SHA `f1fe42cac8f47fdfb3ae77c15ea6c0be50d4352fda408b9642f0fd732ba3695d`。三份无文字/本机路径的proof完整纳入机器报告；独立reference-A/B原文件仅绑定SHA、不复制其本机路径内容，指标已经与本报告诊断逐值核对。

A/B低字符posterior7459/7481仍主导失败；单独约束全局路径并未改善覆盖，不能把global路径解释为低覆盖的主要原因，也不把这些heuristic分数当校准正确率。

实现者正式实验后的完整回归亦为558passed/2既有Windows权限skip/2既有warnings，88.05s。最终脱敏报告入库后的repository checker为147files；远程PR/main CI状态另在交付时核验，不以本地测试替代。

本次交付保留独立显式实验入口和真实证据；默认全局v1不变，不以此验证自动推广来源窗策略。真实文字/音频/权重/HTML仅留ignored Dataset，仓库只提交代码、策略、脱敏数字与hash。
