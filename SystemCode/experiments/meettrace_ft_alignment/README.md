# 最佳FT权重与固定Robust全局CTC对照

独立上游权重干预实验；不修改默认ASR、对齐门槛、公共19schema或HTTP。仅四场dev，不训练、不下载模型、不访问test。真实文字、PCM、logits、权重及逐词诊断仅存ignored Dataset。本目录binding锁定既有123个执行源码/报告/原预测/缓存/音频/checkpoint文件的完整SHA；checkpoint文件集合也严格核验。不调用旧训练run的HEAD guard，不伪装旧训练freeze。

执行必须先由root审查代码/原创离线测试并批准clean commit freeze。整个测量期间执行源码不改；先真实重跑最佳FT四场212原native窗，逐chunk文字/raw generation/native segments精确复现epoch1；全部audio-only预测发布后保留独立ASR摘要。随后ES2011a smoke用fresh Robust fullaudio emissions逐数组精确复现旧缓存，并先逐词/字符/CTC score/resource复现旧native global，再同p对FT文字做global CTC。root复核smoke后才跑其余三场；成功摘要最后发布，取消/异常仅failure证据。

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_ft_alignment.py validate
.venv/Scripts/python.exe SystemCode/experiments/run_ft_alignment.py asr --output Dataset/runs/ft-alignment/asr-v1
.venv/Scripts/python.exe SystemCode/experiments/run_ft_alignment.py smoke --asr Dataset/runs/ft-alignment/asr-v1 --output Dataset/runs/ft-alignment/smoke-v1
# root复核真实smoke后
.venv/Scripts/python.exe SystemCode/experiments/run_ft_alignment.py full --asr Dataset/runs/ft-alignment/asr-v1 --smoke Dataset/runs/ft-alignment/smoke-v1 --output Dataset/runs/ft-alignment/full-v1
.venv/Scripts/python.exe SystemCode/experiments/run_ft_alignment.py diagnose --asr Dataset/runs/ft-alignment/asr-v1 --smoke Dataset/runs/ft-alignment/smoke-v1 --full Dataset/runs/ft-alignment/full-v1 --output Dataset/runs/ft-alignment/diagnostic-v1
```

诊断重新校验全部完整发布后才读取reference正文。每臂独立global/native-local lexical edit path，稳定参考键为原speaker agent、原event index与该event normalize后的token index；重复token也不合并，跨meeting池化加入meeting键。不按相同asr-ID或zip位置跨不同ASR词序列比较。空source窗保留原212窗编号。报告各自raw/candidate分母、unsupported/门槛失败、来源窗disjoint及五档gap（含边界相触的gap0），自动参考raw/candidate时间一致性和参考配对候选覆盖新增/丢失；后者不是ASR词身份变化。原19病例清单精确核对native disjoint集合，展示该source新完整文字/所有paths（可为空）；原19与所有新disjoint独立保留source和landing PCM、两处ref/同模型greedy上下文、source完整raw失败链。所有>1s尾部另有candidate/raw及matched-reference PCM。全部JSON/HTML/PCM进入最后发布的SHA256清单。四份旧greedy词/字符/时间精确复现及8450/16390总错误为严格控制。

候选coverage不等于时间准确率；ASR文字改变使分母、支持字符和lexical匹配subset改变。参考时间来自自动对齐，重复词/editpath存在歧义；same-model greedy不是gold。无主观听音，不作跨任务性能结论，不预设FT一定改善对齐。
