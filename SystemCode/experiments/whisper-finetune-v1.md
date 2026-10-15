# Whisper small 首轮独立微调试验

首轮独立微调已完成3epoch/198updates，完整四场dev选中epoch1：corpus WER30.0305%，原native预训练基线38.0598%；test未使用。clean freeze、checkpoint0真实解码parity、smoke三update独立审核及同run resume均已完成，完整曲线与局限见下文；没有secondary legacy实验。

依赖沿用既有本地ASR环境；普通CI仅增加safetensors0.7.0与experiments import path；不下载真实模型/数据或运行GPU训练，CI仍正常安装声明依赖。普通backend HTTP不导入本试验运行逻辑，旧ASR/alignment执行源码及19公共schema/config不变。

## 固定数据与目标

仅train ES2002a-d/ES2005a-d、现有16k mono PCM16 Array1-01，15418.4640625秒。整数sample的latest-safe-endpoint分窗：每窗最多480000samples；理想30秒点在词内部时，退至15–30秒内最后一个不穿任何speaker词的endpoint；无安全点则显式fallback诊断并拒绝训练等待审查，绝不drop/truncate。

独立核验实得524窗、31空目标、42517lexical events各一次、零crossing、max166 labels；按会43/77/82/89/17/79/78/59窗。所有PCM连续覆盖，空目标保留English/transcribe/no_timestamp/EOS。EOS与PAD同ID，按序列length mask padding=-100，不能把真正EOS按ID mask掉。原始lexical文字按(start sample, agent, source index)排序作目标，保留overlap，speaker身份不是训练输入。源时间量化到samples；零时长词归右侧半开窗，meeting终点点归末窗；合成测试覆盖。

目标采用standard English/transcribe/predict_timestamps=false，不制造不可靠timestamp监督（AMI词时间为上游automatic alignment）。必须明确披露此text-only/no_timestamp训练与timestamp-enabled native推理的差异风险，不能为找到提升暗换主解码协议。训练tokenizer不截断，labels去掉一次SOT、模型forward自动shift加回；448上限硬断言。31空reference不是证明音频完全无声，是冻结lexical策略下的EOS监督。

## 训练与选择

基座固定openai/whisper-small revision973afd24965f72e36ca33b3055d56a652f456b4d及旧model.lock。优化全部normally-trainable参数，保留架构固有固定sinusoidal encoder位置编码，实际total/trainable/frozen names写artifact。

现依赖手写torch loop，FP32参数/Adam moments、BF16autocast、无GradScaler；batch2 × accumulation4 = effective8、drop-last=false，seed0固定shuffle和RNG。**每个累积group**的batch CE mean乘非-100 token数还原sum，所有backward后grad只除一次本group总有效tokens，再clip1.0一次、AdamW step一次；末尾小group同样处理，日志token-weighted。AdamW lr1e-5/betas(.9,.999)/eps1e-8/weight_decay.01/foreach=false/fused=false。warmup10、按最大198updates线性衰减；最多3epoch，每epoch66updates。使用本地4.57.6 gradient checkpointing API(use_reentrant=false)，训练use_cache=false，fresh eval以原native配置/use_cache=true。

每epoch完整四dev全部audio-only预测落盘后才读参考评分；test完全不碰。主评估固定native-timestamp-seek-v1，与现6238/16390=38.0598%基线同音频、同generation、normalizer和reference排序。checkpoint0纳入best，严格较少errors才替换、平局留较早权重；连续2epoch不改善即停，最多3epoch。若训练全变差best仍pretrained，不宣称提升。输出记录每epoch S/D/I、WER、cap/segment越界；原native1cap/58越界不隐去。

## 复现操作顺序

从仓库根运行，使用当前clean commit/source/config绑定的新目录。下列replicate-v1必须尚不存在；已测first-v1/first-v2不可覆盖。旧run的resume要求原run绑定的clean代码freeze及全部输入/配置/hash，不可在后续报告HEAD上直接恢复旧run。实际首轮按checkpoint0/smoke独立审核后续训，复现同样保留该检查顺序：

```powershell
.venv/Scripts/python.exe SystemCode/experiments/run_whisper_finetune.py prepare --run Dataset/runs/whisper-finetune/replicate-v1
.venv/Scripts/python.exe SystemCode/experiments/run_whisper_finetune.py smoke --run Dataset/runs/whisper-finetune/replicate-v1
# 等主审核验checkpoint0 == base、checkpoint3 changed trainable/frozen unchanged、Adamstep3、GPU证据后：
.venv/Scripts/python.exe SystemCode/experiments/run_whisper_finetune.py train --run Dataset/runs/whisper-finetune/replicate-v1 --resume checkpoints/<smoke.json中给出的step-000003目录名>
```

prepare仅读train标签，绑定原audio/ref/index/manifest/base/processor/source与clean HEAD，显式创建不可覆盖cache。cache为真实NumPy/safetensors，feature必须finite float32 80x3000、mask按真实样本长度匹配3000帧。训练前/逐tensor使用时校验hash，最终再次复核全部数据/包+wrapper来源和全git clean/HEAD冻结。

smoke首先保存未训练checkpoint0，再用**新的FineTunedNativeRuntime**加载它，对既有冻结first30s逐token/segment/text parity；不能用旧runtime自重现代替。四个HF loading列表必须全空，无tied missing白名单。smoke本身执行实际首3个optimizer updates，然后保存phase=train/cursor24/completed_epochs0的checkpoint和独立smoke.json，绝不提前评估epoch或发布最终summary。记录真实loading/config/version、BF16状态、deterministic/TF32/GC/cache、观察到的autocast/loss/parameter dtype、GPU能力与peak allocated/reserved。peak allocated超过26GiB即停，不自动改batch/precision/LR。

只有此smoke gate成功，`train --resume`才继续同run轨迹，拒绝倒回checkpoint0重复前三步。每update打印flush的无词面安全JSON（loss/tokens/lr/gradnorm/耗时），dev逐meeting/window打印进度，epoch结束打印完整corpus/所选epoch。无训练进度假报。

## Checkpoint、取消与预算

每25完成updates、epoch末、取消时保存；中途partial group取消则清pending grads并恢复group起点RNG/cursor，weights/Adam仍属最后committed step。两步之间取消也保存最近安全状态；optimizer.step异常可能partial-write，禁止把当前参数保存为合法checkpoint，保留更早durable状态。非finite/OOM/source drift失败，不隐式fallback。每次attempt记累计wall账本，smoke和resume共享7200秒协作式预算，GPU kernel/安全checkpoint IO可能越过触发时刻少量时间；到限保存安全状态并停，不标完整3epoch成功。

全部模型和Adam tensors为safetensors；状态/RNG/param-name mapping为严格JSON，无pickle/torch.load。绑定本run_id、schema、base/source/config/plan/hash与tensor名称/shape/dtype/step/lr，resume只允许本run/checkpoints下完整已发布目录。UUID staging完整校验/fsync再rename，partial永不自动恢复选择；不覆盖老baseline。单run独占.training.lock，只清本次token的锁；硬杀遗留锁须先核验owner已死再精确处理，不自动抢占活进程/递归清理未知内容。

复现资源预算：feature约0.47GiB，checkpoint模型约0.9GiB+Adam约1.8GiB，预留40GiB；原峰值12–24GiB为准备阶段预算，实际smoke峰值见下文。最多2小时，未完成必须报告实际updates/epochs与停止原因。实际GPU forward/grad resume数值/权重变化已由本次smoke及主审独立检查核验；离线合成测试不能替代它们。

Fine-tuned身份显式包含新weights SHA、训练binding、旧base revision和固定native policy；结果model_revision/model_version不冒充旧973模型，Recognition不造词时间。HTTP/health/默认ASR不接入或修改。

## 当前离线验证

test_whisper_finetune.py只用原创事件、scalar gradient backend、NumPy tensor与真实safetensors文件IO；无真实torch/model forward/GPU/AMI训练cache。覆盖所有group token权重、EOS/pad、word-safe分窗、partial/between-step取消及step失败、不串run/乱shape/篡改manifest/partial、同shuffle resume、新wrapper checkpoint0 gate、dev发布屏障、smoke3→同run续训/不误报3epoch及memory gate。按项目pytest配置执行，39项原创合成用例不接触真实训练数据。

首次预检失败保留：`Dataset/runs/whisper-finetune/first-v1` 在零次训练更新、零次forward时被严格generation配置校验拒绝。4.57.6保存会将旧model.config的suppress_tokens覆盖generation_config；现仅在临时配置副本中消除旧迁移字段，保存后恢复原对象。独立核验同时发现fast tokenizer属性虽有English/transcribe，实际backend编码缺两项，旧524个targets最长164；现显式set_prefix_tokens并硬校验实际空串五ID及每个target完整前缀，正确预期最长166。旧失败证据与独立proof保留，不resume或覆盖；修复代码冻结后已使用全新first-v2完成测量。


## 已测首轮结果（2026-10-15）

实际执行代码冻结为 `3bc8870621cb629d1fc62ca7642c2d79b1d7f99f`。first-v2完成3epoch/198updates；[精确summary与哈希](whisper-finetune-v1.summary.json)保留原summary全部字段、每轮每会议S/D/I、模型/配置/数据/source身份及7份主审独立proof原SHA。原始预测、标签、cache和模型仅存ignored Dataset，test未使用。报告提交只补文档与compact evidence，不改变测量执行代码。

| checkpoint | S | D | I | errors / ref | corpus WER | train token mean loss |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| pretrained native | 2062 | 3608 | 568 | 6238 / 16390 | 38.0598% | — |
| epoch1 / update66（选中） | 2373 | 1345 | 1204 | 4922 / 16390 | 30.0305% | 1.222105 |
| epoch2 / update132 | 2306 | 1731 | 1265 | 5302 / 16390 | 32.3490% | 0.759880 |
| epoch3 / update198 | 2408 | 1821 | 969 | 5198 / 16390 | 31.7145% | 0.590557 |

以完整dev总编辑数选epoch1，相对基线下降8.0293个百分点，约21.10%相对WER。删除下降2263，但替换增加311、插入增加636；ES2011a仍51.2126% WER，possible token-cap仍1个，粗片段越界48个保留并标记。该结果不表示所有会议/幻觉/时间质量改善，不是官方AMI基准，也不是held-out test成绩。训练loss持续下降而dev后两轮回升，不能称越训越好；no-timestamp监督/native timestamp推理存在已披露错配，未对回升作单因归因，未追加搜索或改变解码。

选中模型文件SHA256为 `4d2079013bf3f41bea2bb296b73552fd2c093bc5f3e71a8a8c5be23037939bc0`，版本 `whisper-small-ft-native-e7c728a8c927b99fae919b488c4bd926`；checkpoint `Dataset/runs/whisper-finetune/first-v2/checkpoints/step-000066-6c0b0be4668148cfa72364b880ec18e6`。base身份保留原revision，旧模型/结果不覆盖，默认ASR及HTTP不切换，health.processing_ready=false。

RTX5090，torch2.10.0+cu128/transformers4.57.6/CUDA12.8；BF16 autocast、FP32参数/loss/Adam、GC启用、训练cache关闭、deterministic启用、TF32关闭。smoke峰allocated5050391552 bytes（4.70GiB）、reserved5450498048（5.08GiB），是前三步实测而非全部运行峰值。完成summary计时1118.375s在最终数据复查前采样，active attempt ledger1122.438s含末复查；包含smoke/resume活跃运行，排除主审等待，不能当用户端总耗时或跨任务性能基准。无并行GPU训练或CPU全回归干扰本次测量。

主审独立核验：全部524整数分窗/42517词唯一归属/31空目标/最长166labels，全部特征文件hash及finite/masks；cp0所有tensor精确等于base，cp3共478可训练张量改变且1个架构冻结张量保留，Adamstep3正确；198updates连续、每轮524样本恰一次、48823有效tokens，末group4样本仍token加权；15个immutable checkpoints全部文件hash及最终1434Adam tensors/step198和冻结权重；三轮全212窗audio-only预测后评分、最终输入/source未变。首group同原BF16 CE sum与native mean×tokens逐micro精确复现，总1367.203369140625；额外FP32输入CE与FP64诊断互相接近，但与BF16路径存在最多约1.22e-4相对差，不能称FP32检查精确等于BF16训练loss。

验证：673 passed、2 Windows link-permission skips；39项新增原创离线用例、47infra、freeze时checker201文件、pipcheck/diffcheck通过；补充报告后checker202文件通过。真实CPU-only保存proof确认actual tokenizer五ID、四loading列表空及generation语义保存一致；机器路径从提交摘要移除并明确记录原proof SHA。first-v1失败原件与独立双预检拒绝proof完整保留，未覆盖或续训。
