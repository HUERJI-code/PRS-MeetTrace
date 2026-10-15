# 原 native 来源窗 Robust-Libri 对照

独立显式实验，不接入默认服务或 HTTP，不改任何历史执行源码/identity、ASR 文字或质量门槛。使用已锁定 Robust-Libri 权重和原 `Runtime`，每个原始 native 30 秒 PCM 窗使用其完整原目标序列独立 CTC，再按精确样本偏移恢复。没有新增 guard、fallback、clamp、插值或 posterior 筛选。RF400、stride320 的 valid 帧网格及原 26 秒 core±2 秒声学窗在各原窗内部执行。

`outlier-cases.json` 固定全部 19 个既有 global 来源窗无交集候选，只含会议/词 ID/原窗序号；与上一轮 reference-assisted 的 107 个病例取并集，得到 125 词、86 个原窗。既有 81 个 Robust 来源窗必须逐词、逐字符及 CTC score/resource 精确复现，独立新版本不纳入数值比较。正式 fixed 完整发布后由主审核验，才运行全部 212 窗、13,307 词。全场对照是既有 Robust global，而不是 base B；固定病例覆盖率不外推整场。

从仓库根目录使用现有 `.venv`：

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_source_alignment.py audit19 --output Dataset/runs/alignment/robust-source-audit19-v1
.venv/Scripts/python.exe SystemCode/experiments/run_source_alignment.py fixed --output Dataset/runs/alignment/robust-source-fixed-v1
.venv/Scripts/python.exe SystemCode/experiments/run_source_alignment.py full --fixed Dataset/runs/alignment/robust-source-fixed-v1 --output Dataset/runs/alignment/robust-source-full-dev-v1
.venv/Scripts/python.exe SystemCode/experiments/run_source_alignment.py diagnose --fixed Dataset/runs/alignment/robust-source-fixed-v1 --run Dataset/runs/alignment/robust-source-full-dev-v1 --output Dataset/runs/alignment/robust-source-diagnostic-v1
```

必须先提交 clean 实现/协议冻结，再正式运行，不覆盖既有输出。预测只使用 native 来源边界/文字、原音频、既有模型；仅 hash 初始审计及旧诊断作为溯源，不解析其正文。输出真实 PCM、各窗 emissions、公开 WordTimeline、字符路径和整场拼接，summary 最后发布；取消/失败只留 failure 标记。`full` 在加载 Runtime 前核验完整 fixed；诊断在全部预测身份/hash/控制检查后才打开 dev reference。

`audit19` 从已发布旧预测独立重建 19 例全证据，包括全部来源目标 raw 路径、连续无交集 raw 链及 base 对照、全来源与放置位置 reference/greedy 上下文、最大重复串和 57 份精确 PCM/19 HTML。失败探索与初始 v1/v2/v3 证据均保留 hash。机械无交集是直接可验事实；原因解释只作有等级、可多因/不确定的支持性判断，未主观听音。

探索文件的 hash 仅为归档溯源，正常绑定不要求这些临时成功/失败文件存在，也不要求重现历史失败。必需输入仍严格绑定既有正式 report/fixed/full/diagnostic、native、音频、模型及旧执行源码。

诊断保留 125 全病例（含 19 全状态、失败和丢失），并实际 pool global/native-local、raw/candidate、overall/common/new/lost 的参考一致性及全部 >1 秒尾部。保存来源窗 greedy 诊断 WER、ASR WER 不变控制、新增/丢失词面的不一致和位置变化。HTML 含原音频及参考上下文，真实文字/音频仅存 ignored Dataset。

来源窗 containment 为构造性质，不能叫准确率。自动 forced-alignment reference 不属于人工 gold；全局/局部 editpath 可错配重复词，greedy 是同一声学模型，短词可在其它词内部通过字符门槛。来源边界可截断正确词，所以必须报告边界好候选损失，不能仅删异常或报越窗归零。本轮只运行一个固定策略，不搜索新模型/门槛，不替换默认；之后由主审依据完整代价决定后续 Whisper 微调。
