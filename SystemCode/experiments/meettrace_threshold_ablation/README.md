# 固定路径的对齐门槛对照

仅四场dev的CPU离线实验，比较字符geo/peak门槛的放行mask。Whisper文字/词ID/顺序、Robust-Libri模型与全局CTC路径、原raw边界、字符统计和其它失败门槛全部固定；不调用模型、不训练、下载、访问test或改默认服务/独立生产bundle。历史执行文件与公共资产不修改，不调用历史loader冒充其clean HEAD。

## 预注册协议

9臂为geo `.5/.35/.2/.1` × peak `.2/.1`八格，加geo `.5` / peak `0`仅去peak负控制。比较严格沿用`score < threshold`拒绝，任一字符拒则词拒。geo不大于peak，因此geo≥.2时peak .1/.2数学冗余；geo.5/peak0也应精确等于baseline。9臂包含冗余控制，不是9个独立有效方案，不预设“最佳阈值”。代码校验整个阈值偏序单调、baseline原passed词不丢失，所有臂每词raw identity hash相同。词级聚合不属于本协议。

固定working病例为ES2011b/asr-001225，N的geo/peak约.180，I geo约.394，G geo约.441；geo.2无论peak仍拒，只有geo.1/peak.1预期放行。它是解释单字否决的预声明病例，不据此挑全体最优门槛。原word时长、occupancy、unsupported、no_path、边界和internal_blank flags保留；可从raw/char重算项逐项核验。旧diag没有first/last/internal-gap，internal_blank仅严格绑定原flag，blind阶段不假称重新计算。主审另用原概率与targets独立重放路径作为外部控制。

输入绑定含旧123文件绑定、原FT执行source、四ASR prediction与summary链、a smoke/bcd full的FT words/diag/fresh npz、四dev原PCM、reference及历史lexical-pairs/greedy/diagnostic-summary。所有输入逐SHA验证；blind允许reference二进制hash，不解析其正文。原baseline必须精确8195/16135、62578 normalized chars、113 unsupported，来源窗异常2/max10.10246875秒。帧/32字表、float32 log_probs归一、float64原grid也检查。不重算/移动CTC时间以制造改善。

## 阶段与发布

先审代码和原创离线测试，clean LF commit冻结后经主审释放才正式运行：

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_threshold_ablation.py validate
.venv/Scripts/python.exe SystemCode/experiments/run_threshold_ablation.py blind --output Dataset/runs/threshold-ablation/blind-v1
.venv/Scripts/python.exe SystemCode/experiments/run_threshold_ablation.py diagnose --blind Dataset/runs/threshold-ablation/blind-v1 --output Dataset/runs/threshold-ablation/diagnostic-v1
```

输出目录必须全新且在Dataset内，拒绝链接/路径逃逸和覆盖；取消、超时或篡改无success。所有9×4臂JSON完成并逐word/raw identity/gates/统计严格reload后，blind-summary最后发布。diagnose先重验全部输入及blind文件集合、SHA和语义，才解析四场dev reference；期间源码/head漂移拒绝成功。diagnostic-summary最后发布，绑定所有私有JSON、HTML和PCM的SHA。协作deadline默认3600秒，单次hash/NumPy操作不是硬中断；逐块hash与循环检查取消。输入固定且单meeting读概率数组，JSON64MiB、诊断文件2048项/512MiB、单PCM片35秒预算。

## 对比与局限

每臂by-meeting及实际行池化给出raw/supported/candidate分母、候选率、保留/新增/丢失（必须0）及来源窗无交集（含边界相触gap0）。词时间边界没有变；整体误差分布变化仅来自候选组成变化。原passed稳定集、所有raw路径、候选集合和新增集合分别展示，不能把稳定词自身不变的时间称为改善。

所有臂使用同一冻结文字的global/native-local lexical edit path，后置从reference独立重建并精确校核旧FT pairs。参考稳定键为meeting+agent+原event index+该event规范化token序号，重复token实例不合并；空source不重新编号。每scope/pool报告token-pair与distinct-word数量，起点/终点/中点绝对误差median/P90/P95/max及>.2/>1/>2秒、overlap/zero-reference、未配对unknown。统计从实际行池化，不均值会议百分位。

non-equal自动词错配、未配对、重复token、scope配对不一致、参考重叠/零时长、>1秒和source-disjoint都是风险代理；给各层计数、union、all-intersection及pairwise intersection，不能相加当独立病例。unknown不等于错词，自动参考不是gold，没有人工真误放率或准确率结论，不声称已主观听音。

病例规则在code commit冻结：强制working与两原source异常；五层（lexical-equal且raw midpoint≤.2秒的score-only拒词、non-equal词、重复参考token、raw midpoint>1秒、baseline passed）各最多3例，按SHA256(seed|meeting|wordID)最小排序，跨层去重并保留标签。seed为`meettrace-threshold-cases-v1`，全部选择在blind屏障后执行，不参与放行。私有HTML/JSON含完整source raw失败链、source与landing精确PCM、参考与同模型greedy上下文；所有新增起/终/中任一>1/>2秒和新source异常另存完整清单。分层过采样病例不能外推全体。真实文字、参考、音频与逐字符路径只在ignored Dataset；Git报告仅数字、IDs与hash。

## 已完成测量

clean freeze `f203f113c04b8cb25e9e1d9d1c2c95a9e6ef843d`完成blind与diagnose，主审独立重放原4场路径、全9×4 masks及全部诊断/52份PCM。最宽臂候选8195→9955，但新增global配对中点>1/>2秒14/5、终点43/11，unknown351；working仅.1/.1通过，原passed自身时间不变。报告与脱敏数字见[对照报告](../threshold-ablation-v1.md)及[summary](../threshold-ablation-v1.summary.json)。792本地测试通过/2skip，41新增原创测试；默认和生产bundle不变。

上述实验loader要求同一clean执行freeze；后来文档提交与main不会伪装原HEAD。历史blind/diagnose重新载入需clean `f203f11`及原Dataset，重新复现必须获审后用全新输出目录。生产bundle按其source/政策兼容，与本实验HEAD guard无关。
