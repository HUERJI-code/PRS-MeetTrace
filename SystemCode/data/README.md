# AMI 共享开发子集（A 第6步）

A/B/C 共享[冻结清单](ami.selected.json)，先按完整系列划分再裁片。本步已真实下载、解码和验证16场录音及转录关联标注；未执行模型训练、模型专用裁片、模型下载或推理。它是开发子集，不能声称完成完整 AMI benchmark 或得到模型效果。

## 选择、来源与许可

采用官方 **Scenario-only** 分区：train为ES2002、ES2005；dev为ES2011；test为ES2004，每系列完整保留a/b/c/d，共8/4/4场。[官方划分](https://groups.inf.ed.ac.uk/ami/corpus/datasets.shtml)另有Full-corpus与Full-corpus-ASR，本子集虽也保持其同名系列归属，报告仍明确写Scenario-only development subset。所有ASR/VAD/speaker片段继承meeting split，不能分别随机拆分。

固定 **Array1-01单个房间远场麦克风**，16kHz mono PCM16。端到端推理只接音频，不输入耳麦录音、真实人数、身份或人工语音区间。[信号说明](https://groups.inf.ed.ac.uk/ami/corpus/signals.shtml)和 `corpusResources/meetings.xml` 提供参与者映射。A/B/C/D是每场NXT agent，不是跨场物理身份：ES2002d的C/D映射改变，reader必须逐meeting读取 `global_name`。程序检查官方归属、四场完整、系列内物理参与者集合稳定和跨split物理参与者交集为空。

[官方下载](https://groups.inf.ed.ac.uk/ami/download/)的manual annotations 1.6.2包（2017-04-10许可更新，内容沿用2014发布）及录音遵循 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。归属注明 **AMI Meeting Corpus, AMI Consortium**，附corpus/许可链接和变更说明。原始README及 `LICENCE.txt` 保留本地；README仍写旧内容版本1.7，不作为下载包版本。未获取自动标注包、视频、其它通道或完整corpus。

清单记录固定官方HTTPS URL、完整文件实际bytes与SHA256。全部checksum都是 **本次本地观察值，不是上游发布的checksum**。固定源内容改变时失败，不能静默替换cache。

## 实际核验规模

[共享审计](ami.audit.summary.json)仅提交ID、split、时间、hash、统计、异常标注ID和来源；音频、XML、转录文字与参与者发言都留在ignored Dataset。

| Split | 完整系列 | 场数 | 实际PCM秒数 |
| --- | --- | --- | --- |
| train | ES2002、ES2005 | 8 | 15418.4640625 |
| dev | ES2011 | 4 | 6293.504125 |
| test | ES2004 | 4 | 7951.50675 |
| 合计 | 4系列 | 16 | 29663.4749375（约8.24小时） |

原始录音共949237016bytes，manual ZIP为22887865bytes；仅提取131文件：64 words、64 segments、meetings.xml、README、LICENCE。实际98850个word-layer事件，其中81233个lexical words；7564个transcription segments。train/dev/test物理参与者数为8/4/4，跨split重合0。时长按完整读取的WAV帧计算，不使用metadata名义duration：ES2005a名义958秒，实际477.877375秒。不会为名义duration补零、截短或改变公共3600秒/200MiB政策。

## 标签定义与异常

[官方转录说明](https://groups.inf.ed.ac.uk/ami/corpus/transcription.shtml)：文字经过人工转录/复核；word/phoneme时间来自自动forced alignment，不能写成手工精确词边界。Transcriber segment源自能量预分段，再人工调整。模块保留原文件、NXT ID、原始时间属性和timing provenance，不执行对齐或补造时间。

`read_meeting()` 提供每agent的全部word-layer事件、lexical文字、关联segment、speaker参考区间和物理参与者ID。支持NXT namespace、单ID与range href（按文档顺序），拒绝缺失/重复ID、错置meeting/agent、坏引用、重复引用及未关联事件。词和含lexical的segment时间必须有限、有序、处于实际音频内。

Punctuation、vocalsound、nonword、gap、disfmarker和transformerror保留为事件；punctuation不进入lexical文字。缺少源事件时间显式 `not_supplied`。真实选集有13个nonlexical事件逆时，以及ES2011c.C的1个只关联nonlexical事件的segment逆时；保留 `source_raw_time`、reason与 `time_validity=invalid_excluded`，可用时间为空，审计逐条列出，不成为参考interval。含lexical segment任何坏时间仍失败，不能静默修复或使用相邻词补时间。

**Speaker reference**使用含lexical speech的transcriber segments，分别保留speaker区间和重叠。**VAD reference union**为这些区间的跨speaker并集，包含segment内停顿，排除纯nonlexical segment；不是逐音素精确边界，也不是模型输出。词与其关联segment的边界差异另记audit（当前为0）。下游改用其它计分口径必须明确记录。

## 命令与产物

使用后端已声明的依赖（含PyAV18.1.0、NumPy2.3.4），不需要系统FFmpeg或新模型依赖。激活项目虚拟环境后，在仓库根目录运行：

```bash
python SystemCode/data/run.py plan
python SystemCode/data/run.py download
python SystemCode/data/run.py prepare
python SystemCode/data/run.py validate
```

任意cwd可用 `python <repo>/SystemCode/data/run.py ...`；默认路径锚定repo。只有download访问网络，prepare/validate必须有完整本地源。`--dataset-root Dataset/another-run`只能是repo相对、处于ignored Dataset内；拒绝绝对路径、`..`、symlink、Windows junction/reparse。`--manifest <path>`可读另一份审阅过的清单（相对路径也锚定repo），仍强制同样完整4系列/分区/通道；CI用原创小夹具同形清单，不改变选择政策。失败返回非零；Ctrl+C/SIGTERM取消返回130，网络连接/read最多在30秒socket timeout后响应取消。

```text
Dataset/                            整体Git忽略
  raw/
    ami_public_manual_1.6.2.zip      完整manual包，固定hash
    <meeting>.source.json           完整下载的观察证据
    audio/<meeting>.Array1-01.wav   固定官方房间通道
    annotations/                    selected XML与原许可
  prepared/ami-selected-v1/
    <meeting>.wav                   第5步decoder标准PCM
    <meeting>.audio.json            decoder/源hash/PCM帧/normalized hash
    <meeting>.reference.json        字词/事件/segment/身份/参考interval
    references.index.json           标签/评分索引
    inference.audio-only.json       仅音频路径/hash、ID、split、时长
  runs/ami-selected-v1.audit.json    完整检查统计与源异常
```

唯一临时文件完整写入后atomic hard-link发布；不会覆盖existing产物。同内容可重复复用，不同内容collision失败。完整cache须hash/bytes一致才跳过网络；恢复只下载缺失文件，中断文件从头重传，不拼接未经验证的byte ranges。每文件最大200MiB（manual32MiB）、最多3次、30秒socket timeout和每次900秒deadline；拒绝转跳非官方HTTPS。ZIP所有entry先检查路径、重复/大小写冲突、特殊文件、文件数/展开大小/压缩比，再流式提取selected文件；CRC/截断错误失败。普通失败/取消只删除本次随机temp，硬杀可能留下ignored临时文件，不自动递归清理未知内容。

音频复用仍核验source身份、normalized hash、完整PCM与 `PreparedAudio` 的rate/channel/samplecount/duration/PTS，沿用第5步120秒解码timeout及3600秒/200MiB边界。16场音频和reference均成功后发布总索引。部分失败可重复prepare恢复；矛盾产物必须调查或换新Dataset子目录，不能自动覆盖。validate只读地复查所有源、ZIP提取内容、prepared PCM、reference和audit。

## B/C 读取与后续边界

把SystemCode/data和SystemCode/backend加入Python import path（pytest已配置）：

```python
from meettrace_data.index import SharedDataset
from meettrace_data.manifest import REPOSITORY

data = SharedDataset(REPOSITORY / "Dataset")
reference = data.reference("ES2002a")        # 训练标签/评分，不能送端到端推理
audio_inputs = data.inference_inputs("test") # 仅音频输入，核验PCM/provenance
crop = data.crop("ES2002a", 10.0, 12.0)      # 原始秒轴，自动继承train与series
```

Reader绑定canonical manifest SHA256和标准meeting路径，拒绝旧索引、错置音频、误改时长或reference provenance；单场读取不重复扫描整个corpus，完整检查使用validate。所有ASR/VAD/speaker裁片必须继承 `crop_identity()` / `SharedDataset.crop()` 的split，模块不提供独立随机拆片接口。train用于训练专用标签准备，dev选参数，test仅最终评分。本步只提供共同reference/index/时间映射，未生成Whisper配对、非重叠speaker训练片段或逐帧VAD标签；未实现模型、完整pipeline或收费API。

`test_shared_ami_data.py`现场生成原创小XML和脉冲PCM，覆盖16场离线prepare→resume→validate、真跨cwd CLI、NXT与源异常、split/物理参与者泄漏、下载/ZIP/缓存/取消/collision、错置index/时长和Windows junction。CI不下载AMI或模型。19公共schema形状保持；既有HTTP/存储/audio及47项infra回归继续运行，远程结果以本步PR为准。
