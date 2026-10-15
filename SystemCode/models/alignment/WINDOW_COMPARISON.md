# 显式 native 来源窗 A/B 对照实验

只验证固定ASR/声学权重/质量门槛下来源窗约束的效果，不自动替换v1服务。原 `run.py`、CtcAlignmentService、CTC/归一化/POLICY/model lock和已提交v1证据完全保持。新入口 `run_window_comparison.py`，独立protocol/identity/version，仍返回19公共schema既有形状。

两臂都按已经绑定的212个native原ASR窗start/end sample与chunk.text.split()计数切分原Recognition，保留全部13307词ID/文字/顺序/ASR版本，failed双null。不重跑Whisper、不换模型、不调任何posterior/时长门槛，不提供reference/native粗segment/VAD/人数提示。

A先用v1 Runtime计算整场emissions，再用原服务全局CTC重算；公开WordTimeline、全部字符诊断与CTC score/resource必须与冻结v1逐值完全相等，否则停止。保存全局emissions/中心与SHA，再按来源窗完整valid-convolution支持取子集：`start+199.5+j*320`，`j < max(0,(end-start-400)//320+1)`。start必须是320倍数，不重算/拉伸声学帧。跨来源边界的400样本RF帧显式丢弃并逐帧记录support/center/boundary；这是收窄合法搜索域的组成部分，无新增source质量gate。

B从原PCM逐native来源窗精确裁片，调用不变Runtime/service，再加精确`start_sample/16000`还原原轴。30秒crop内部仍采用v1 Runtime的26秒core/左右2秒context策略；因此B与A合法帧网格相同，但声学processor/上下文输入发生改变。不是单个30秒模型forward的第三种协议。短尾/空文字/仅标点/OOV保持，低于RF不造帧。任何候选若超合法窗范围直接报错，不静默clamp/插补。

```powershell
.venv/Scripts/python.exe SystemCode/models/alignment/run_window_comparison.py infer --output Dataset/runs/alignment/new-source-window-predictions
.venv/Scripts/python.exe SystemCode/models/alignment/run_window_comparison.py diagnose --run Dataset/runs/alignment/new-source-window-predictions --output Dataset/runs/alignment/new-source-window-diagnostic
```

infer先绑定native/v1提交报告与原证据、原执行源码SHA，输出A/B WordTimeline、私有diagnostics、每场全局emissions、全部B裁片及数字/hash `prediction-summary.json`。输出目录必须新建，失败/取消只留部分证据+best-effort failure，无成功summary。代码及协议先clean commit冻结，运行中源码变动拒绝成功发布。模型仍只使用已下载的固定offline cache/既有.venv，无新依赖/模型下载或HTTP生命周期注册。

diagnose是独立后发布命令：先验证全部四场A/B预测、源绑定、global npz与timeline/diagnostic hash、原词身份及完整成功标记后，才读取dev reference正文。报告overall/permeeting候选覆盖与common/new/lost，实际pool词面相同editpath token-pair值计算中位数/P90，不平均场内quantile；统计<=.2/<=1/>1/>2与正区间相交。lost组只报告它们在v1的候选参考一致性，避免为丢失候选伪造新时间。

参考词时间来自上游自动forced alignment，非manual gold。编辑路径重复词/重叠语音匹配可能平移，甚至产生几十秒差；这些是词面匹配子集的参考时间一致性诊断，不能称实际时间误差、总体准确率或WER提升。来源窗外数为0由搜索域约束产生，不能当准确率证据。

本地HTML提供原音频、原ASR、v1/A/B候选与匹配自动reference区间，额外提供远处匹配参考的原音频上下文。固定覆盖旧13个source-disjoint词所在窗与旧10个smoke窗，再系统加入所有新/变差>1秒参考中点差所在窗、所有A/B及v1>2秒尾部；不挑选只改善样本。全部>1秒token-pair尾部写私有tail-cases.json。未进行主观听音，需人实际回听判断重复词配对/参考/预测何者有误。真实文字/音频/权重仅留ignored Dataset，提交报告只含数字、ID、策略与hash。

正式结果见[对照报告](../../experiments/ctc-source-window-comparison.md)及[脱敏汇总](../../experiments/ctc-source-window-comparison.summary.json)：v1/A/B候选5530/5500/5479，不支持提高覆盖率假设；匹配参考长尾下降伴随好候选损失，默认v1不替换。
