# 当前 base 与 Robust-Libri 固定对照

这是 A 第9步独立、显式实验，不替换默认v1。代码/lock/病例列表在本包，报告在包外；旧alignment动态identity、ASR与失败审计/来源窗A/B的历史源码和证据保持原样。仅使用既有`.venv`依赖，未训练、微调、访问test、重跑Whisper或下载其它模型。

## 官方固定依赖

唯一新模型：[Meta/Facebook Wav2Vec2 large robust ft Libri 960h](https://huggingface.co/facebook/wav2vec2-large-robust-ft-libri-960h/tree/5d28473cc25ef7b338c9f731fe55626c4b082f58)，revision `5d28473cc25ef7b338c9f731fe55626c4b082f58`，Apache-2.0，16k English。模型卡归属 Meta/FAIR；它是多域预训练后在LibriSpeech 960h微调的固定公开checkpoint，不是新增团队训练模型，也没有针对本地AMI适配。官方模型卡随权重保留。

`model.safetensors`：1,261,938,632 bytes，SHA256 `01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`（官方Hub LFS）。其余6文件size/SHA由固定revision官方resolve原字节核验，完整见[model.lock.json](model.lock.json)。原API元数据在ignored `Dataset/cache/robust-libri-official-metadata/`，锁记录其SHA；权重位于ignored `Dataset/checkpoints/alignment/wav2vec2-large-robust-ft-libri-960h/<revision>/`，不可放pickle/额外文件或覆盖不相同缓存。

实际safe_open为424 tensors，含F32 `wav2vec2.masked_spec_embed[1024]`，所以保留官方config，`inference_config_overrides={}`，不套用base的训练mask兼容override。strict safetensors/local_files_only加载，missing/unexpected/mismatched/error四列表必须存在且全部空；不忽略或随机补权重。

官方config为24层、hidden1024、layer norm与stable layer norm，conv kernels `[10,3,3,3,3,2,2]` / strides `[5,2,2,2,2,2,2]`，RF400/stride320，blank0/vocab32。独立字表映射例如`A=8`，不能解释base logits。官方processor要求16k/do_normalize=true/return_attention_mask=true；每次unpadded单音频推理显式传完整all-one mask。依据[Transformers Wav2Vec2文档](https://huggingface.co/docs/transformers/v4.57.1/en/model_doc/wav2vec2)及本地4.57.6配置/模型实现，不复用base group-norm无mask假定。

float32 CUDA:0/eager/eval、seed0、deterministic、TF32关闭、CUBLAS `:4096:8`，无autocast或CPU fallback。固定已装torch2.10.0+cu128、transformers4.57.6、safetensors0.7.0、numpy2.3.4。每次记录实际loading、有效config、版本/设备/显存/耗时；跨同时任务或协议不作性能比较。

## 两个分开的预测协议

1. **固定病例**：复用前次已发布107词（原v1分层选择95失败+12通过控制，抽样有reference-assisted性质）。[fixed-cases.json](fixed-cases.json)只含meeting/word_id/source_index及来源说明，不含词面/参考/时间。正常推理只解析这份锁定列表，对原samples仅做文件SHA核验，不解析其中reference/context正文。病例归属81个唯一native来源窗（20/20/21/20），逐原30s PCM和完整原chunk.text targets推理、准确恢复整数样本偏移后提取107词。**base对照是已绑定旧B原窗结果**，另实际重跑c24/d2并要求全部公开词/字符诊断/CTC精确复现。不新挑病例，不用参考时间裁音频。此阶段coverage不外推全场。
2. **全四场dev**：固定病例全部发布并校验成功后，使用同旧v1的26s core±2s声学窗、完整valid-conv全局网格及原全局CTC，对全部13,307个Whisper原词对齐。**base对照是旧v1全场5,530候选/7,777失败**。直接复用未改动的`candidates`、归一化、标准CTC float64/checkpoint预算和所有posterior/时长/blank门槛。全场emissions保留供独立复验。

两阶段都保留原词ID/text/order/ASR model_version/revision1；独立alignment_version包含实验identity和phase，failed双null。时间仍为RF中心`199.5+j*320`映射的原录音秒，无padding伪帧、拉伸、来源窗跨界clamp或漏词插补。短于RF无帧，空/unsupported/坏路径/取消按旧语义处理。

## 冻结与运行

源文件、锁、固定病例及复用审计代码hash进入新identity；正常产物携native/base/model/旧import/source bindings。fixed摘要的107词逐值从已校验base B与Robust timeline重建，controls必须精确c24/d2；full必须绑定该fixed摘要SHA，缺失/中断/混跑先拒绝再加载GPU。成功摘要最后发布；失败/取消保留部分产物及failure，无成功摘要。输出目录必须全新。

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py download
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py validate
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py preflight --output Dataset/runs/alignment/robust-libri-preflight-v1
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py fixed --output Dataset/runs/alignment/robust-libri-fixed-v1
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py full --fixed Dataset/runs/alignment/robust-libri-fixed-v1 --output Dataset/runs/alignment/robust-libri-full-dev-v1
.venv/Scripts/python.exe SystemCode/experiments/run_robust_alignment.py diagnose --fixed Dataset/runs/alignment/robust-libri-fixed-v1 --run Dataset/runs/alignment/robust-libri-full-dev-v1 --output Dataset/runs/alignment/robust-libri-diagnostic-v1
```

下载可在冻结前完成。正式预测必须在代码/协议/lock/tests审查通过后clean commit冻结；整个fixed/full/diagnose期间不改执行源码。preflight只加载不forward；首次正式病例forward需监控实际进度，不把长时间无输出当成功。

## 完成预测后的诊断

diagnose重新验证全部81窗fixed、4场full、emission hashes、词身份、版本与同一次run binding后，才读取四场dev参考正文；结束再核验，最后写diagnostic成功摘要。输出coverage/failure reasons、common/new/lost、全部107词固定窗与全场状态/时间变化、无reference的来源窗偏离、global/native-local lexical-equal的**raw（含failed）与candidate**自动参考时间一致性。新增候选记录词面非equal、跨模型raw位置变化以及全部>1s参考尾部；固定107还记录Robust原窗与全场raw变化。位置变化是协议/模型分歧，不是准确率或独立真值。

两模型各用自己的字表argmax-collapse计算greedy diagnostic WER，同ASR frozen scorer；base greedy必须精确复现前审计64.5577%控制，Whisper WER仍38.0598%。greedy同属各自声学模型，不是独立真值或新ASR基线。不同模型posterior没有保证校准可比，同门槛只是这轮控制，候选覆盖增加不意味着时间更准确或模型全面优于，更不自动替换默认。

全局/局部lexical edit path可能误配重复词，参考时间来自上游自动forced alignment，不是manual gold；候选subset统计不能冒充总体准确率。所有107病例包括bad/lost/uncertain均有本地HTML，展示四种路径、原source audio、raw及matched-reference±2s PCM、ASR/reference/greedy/字符分数。没有主观听音。真实词面/音频/诊断只留ignored Dataset；提交仅脱敏数字与hash。

固定正式结果和不利案例讨论见[对照报告](../ctc-robust-libri-comparison.md)及[脱敏summary](../ctc-robust-libri-comparison.summary.json)。本实验不替换默认v1。
