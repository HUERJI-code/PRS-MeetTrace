# MeetTrace 安装与用户指南

模型入口分为已发布默认 CLI 与 A 本地 turn/segment 候选。候选仅能在 A 已有本地实现工作区调用，普通克隆不含该代码；Dataset 输出不会自动显示于网页。 参见[处理路线、调用前提与验证边界](../Miscellaneous/A_PROCESSING_ROUTES.md)。

更新：2026-10-28。维护人：B（2026-10-27 起由 C 转来，B 同时负责网页与导出）。本指南对应当前开发版本，不代表完整系统验收完成。

## 当前可用范围

网页已提供上传、会议列表、处理进度、按话轮显示的转写与回听、Speaker 筛选、复核标记、摘要来源跳转、摘要重试和 TXT/JSON 导出。正常上传完成音频准备后仍停在 queued/vad；普通模式的 `processing_ready=false` 表示未启用模型处理，等待不会自动生成转写。显式模拟数据可用于界面联调，必须保留 Mock 标记。

2026-10-28 当前交付状态：显式 `--model-services` 已接入真实 TCN VAD、冻结 medium/v5 整段 ASR/全局 CTC 与 B speaker/词级合并；独立 `--summary-services` 已接入真实摘要和重试。新克隆在同机 Windows/Python3.12 全新 venv 中通过依赖安装、A 公开包与 B 公开预训练 snapshot 匿名下载、B 私有 Release 微调权重授权获取（需仓库权限；C随仓库）、67.84秒语音及2秒静音、导出、原音频 Range206和重启持久化查询；不等于跨平台验收。原用户后端已完成1113.845375秒 ES2011a 真实 `gpt-6-luna` / reasoning `none` 摘要，19项引用ID/版本均合法；仍有轻微语气/范围增强、一项局部证据不完整、证据宽及冗长限制，不代表全面摘要质量通过。普通启动仍仅准备音频并停 queued/vad；以上功能验收不替代系统定量评价，DER 因缺原评分器仍未验收，本地 turn/segment 候选不在本次发布范围。

## 安装与启动

从仓库根目录运行。后端支持 Windows/Linux，项目基线 Python 3.11；前端使用 Node 22.12+ 和 npm（CI 使用 Node 22）。macOS 上的音频工作进程目前不受支持，不能据此平台宣称上传完整流程通过。

```bash
python -m venv .venv
```

Linux 激活：`source .venv/bin/activate`；Windows PowerShell 激活：`.\.venv\Scripts\Activate.ps1`。随后运行：

```bash
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py --port 8000
```

打开 `http://127.0.0.1:8000/api/v1/health` 检查后端状态。`backend=ready` 不代表处理模型已就绪。接口说明位于 `http://127.0.0.1:8000/docs`。

另开终端，从仓库根运行：

```bash
cd SystemCode/frontend
npm ci
npm run dev
```

浏览器访问 `http://localhost:5173`。默认前端将 `/api` 代理到 `http://127.0.0.1:8000`；更换后端端口时，在启动前端的环境中设置 `MEETTRACE_BACKEND_URL`。

数据库和音频默认保存在本地 `Dataset/runtime/`，不要提交 Git。服务使用的数据库与文件目录成对绑定，不要仅移动其中之一。配置不会自动读取 `.env`；详细路径、恢复和环境说明见[后端 README](../SystemCode/backend/README.md)。

## 显式真实模型与摘要模式

须使用包含当前实现及固定发布配置的代码版本，在已激活的独立 venv 中安装完整模型依赖：

```bash
python -m pip install torch==2.10.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install --only-binary=av,numpy -r SystemCode/backend/requirements-models.txt
python -m pip check
```

需要可用 CUDA:0；CI 基线为 Python 3.11，已有本机模型验证环境为 Python 3.12。A 包在显式模型启动时，若默认目录不存在，会从固定[公开 Hugging Face 仓库](https://huggingface.co/Mizhiwu306/prs-meettrace-whisper-medium)校验下载约4.3 GB；有效本地包离线复用。全新使用者无需执行发布者的 `export`。按 [speaker 安装说明](../SystemCode/models/speaker/README.md)取得 B 的私有 GitHub Release 微调权重（需要仓库访问权限，本次已验证授权获取）及公开 HF snapshot（可匿名下载）；C 的 `SystemCode/models/vad/candidates/tcn.npz` 已随仓库提供。所有资产通过各自 lock 校验。普通启动和 health 不下载模型。

按[后端说明](../SystemCode/backend/README.md)配置依赖与模型路径；按[摘要说明](../SystemCode/backend/meettrace_backend/summary/README.md)仅在服务器环境配置 provider 与密钥。配置不会自动读取 `.env`，不要把密钥写入命令或仓库。显式启用真实模式：

```bash
python SystemCode/backend/run.py --port 8000 --model-services --summary-services
```

仅转写可省略 `--summary-services`；已有转写的摘要重试可只启用 `--summary-services`。启用摘要后实际生成或重试可能产生费用；启动不请求 provider。以 health 分别检查转写与摘要就绪；有限本机验证不替代目标设备完整验收。下方模拟演示和既有标注截图仅用于界面说明。

## 显式模拟演示

在支持的后端平台、已激活环境下，从仓库根创建模拟会议：

```bash
python SystemCode/backend/run_pipeline_demo.py create --scenario success
```

停止普通后端，再使用模拟目录启动。Linux：

```bash
export MEETTRACE_DATABASE_PATH=Dataset/demo/meettrace.sqlite3
export MEETTRACE_STORAGE_PATH=Dataset/demo/meetings
python SystemCode/backend/run.py --port 8000 --demo-services
```

Windows PowerShell：

```powershell
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
python SystemCode/backend/run.py --port 8000 --demo-services
```

`--demo-services` 显式提供模拟摘要重试。其它演示场景为 `silence`、`processing-failure`、`summary-failure`。这些场景验证状态和界面，不衡量模型准确率；普通上传也不会因此变成真实模型流程。`--database`/`--storage` 的相对路径按仓库根解析。结束演示后关闭终端，避免将演示环境变量带入普通服务。

## 网页操作

> 截图说明：除上传与等待页外，截图中的会议使用 AMI dev 会议 ES2011a/ES2011b 的真实录音，语音区间与说话人来自 C 的 TCN VAD 和 B 的微调说话人模型，但**词来自 AMI 人工参考文本而非 ASR**，摘要条目为界面示例脚本生成。截图保留的是旧版界面，按钮、摘要来源和导出以本文当前操作说明为准；不代表系统识别或摘要质量；会议标题中的 `[WALKTHROUGH]` 即此标记。

### 1. 上传录音

在 Meetings 页的 **Upload a recording** 中拖入或点击选择英文 WAV、FLAC、MP3、M4A 文件，可填写 Title（默认用文件名），再点击 **Upload**。上限为 200 MiB、60 分钟；支持 1–2 声道、8–96 kHz。上传进度条反映浏览器实际发送的字节；发送完成不等于处理完成，音频是否合法由后端解码检查。

顶部黄色提示 "Speech processing is not connected on this server yet" 表示当前服务器未启用或未就绪真实模型处理；普通模式的录音完成解码后会排队等待，真实处理需按前文启用模型模式并检查 health。

![会议列表与上传](images/user-guide/01-meetings.png)

### 2. 查看处理状态

在 **Recent meetings** 点击记录进入会议页；刷新页面或重新打开浏览器后仍可从列表找到它。处理卡片按阶段显示（Upload → Audio preparation → Speech detection → Speech recognition → Word alignment → Speaker analysis → Transcript merge → Summary），进行中时自动更新，不显示虚构的百分比。失败的阶段显示红色并在顶部说明原因。

普通模式停在 Speech detection（queued/vad）并显示蓝色说明；启用模型模式且依赖就绪后才会继续处理。模型准备期间或真实队列等待也可能显示 queued/vad，应结合 health 和当前任务状态判断。Recording 卡片显示时长、文件、格式与源音频参数。

![等待模型处理](images/user-guide/02-waiting.png)

### 3. 阅读转写与回听

有转写后，主栏依次为摘要、播放器和转写，处理状态与录音信息移到右侧。

![会议页概览](images/user-guide/03-meeting.png)

- **话轮**：同一说话人的相邻连续发言按话轮分组，内部按现有标点和阅读长度显示为短句段；不新增标点、不修改原文，也不生成新的句级时间。左侧时间是话轮开始时间。Speaker 标签（Speaker 1、Speaker 2…）只在本录音内有效，不代表真实姓名；颜色在转写、播放器时间轴和摘要来源中一致。
- **回听**：点击左侧时间从该段开头播放；点击短句段从对应原始来源片段的起点播放（键盘可用 Tab 聚焦后按 Enter 或空格）；悬停可查看来源片段的精确起止时间和复核信息。同一来源被拆成多个显示切片时，它们仍共用原始 ID 和完整时间，不能视为各句精确对齐。拖动文字选择不会触发跳转。时间不可靠的文字共用原转写中前一个可靠片段的播放起点，连续失败也不另造时间；筛选不会改变起点，原说话人行与短句分段保持不变。
- **播放器**：滚动时固定在顶部。时间轴按说话人着色，点击或拖动可跳转；聚焦时间轴后，方向键移动 5 秒，PageUp/PageDown 移动 30 秒，Home/End 跳至首尾。
- **跟随**：播放中当前句子以说话人颜色高亮，段落左侧显示色条；**Follow playback** 开启时自动滚动到正在播放的位置，再次点击可关闭。

![按话轮显示的转写与复核标记](images/user-guide/04-transcript.png)

### 4. 复核标记

系统不会隐藏不确定的结果，需要人工核实的地方有两种显示方式：整段都适用的提示显示为说话人旁的徽章；只涉及其中几句且时间可靠的提示显示为这些词下方的虚线，鼠标悬停可看原因。时间不可靠的文字不显示虚线，仍可悬停查看说话人和重叠等复核原因。

| 标记 | 含义 | 建议 |
| --- | --- | --- |
| Check speaker（琥珀色） | 说话人归属不确定，或无法判断是谁 | 回听确认是谁在说 |
| Unknown speaker（灰色说话人） | 这段话没有可靠的说话人 | 回听确认 |
| Uncertain | 说话人置信度偏低，但未要求复核 | 有疑问时回听 |
| Overlap（蓝色） | 多人同时说话，文字可能只归给其中一人 | 回听，注意被遮住的另一人 |
| No timing | 这些词没有可靠时间 | 若前文有可靠片段，从前一个可靠片段起点近似回听；悬停明确说明。开头无前置起点时不可回听 |
| Needs review | 因其它原因需要复核（例如时间只是粗略定位） | 回听核对文字和说话人 |

### 5. 筛选

- 点击说话人标签只看这些人的发言，可多选；**All speakers** 恢复全部。标签旁的时间是该说话人的总发言时长。
- **Needs review** 只列出需复核或无时间的句子，旁边数字是数量；可与说话人筛选叠加。筛选后每句通常单独成段，原因直接显示为徽章。筛选不会把原本不相邻的句子拼成一段。
- 筛选时播放器时间轴上被隐藏说话人的色块会变淡。

![只看需复核的内容](images/user-guide/05-needs-review.png)

### 6. 摘要与来源

摘要卡片列出 **Key points**、**Decisions**、**Action items**；负责人（Owner）和期限（Due）只在已知时显示，不会自动填写真实姓名。点击摘要正文回听其引用的原录音（也支持 Tab 后按 Enter 或空格）：系统从该条全部来源中选择可回听起点最早的片段，滚动并标记被引用的转写；无可靠时间的引用从其前一个可靠片段起点近似回听，悬停会说明；如果筛选隐藏了它，会先清除筛选。当前界面不显示逐条来源时间按钮。没有自身可靠时间或可用前置起点时正文不可点击，并提示 “No timed source available.”；录音不可用时提示 “Recording unavailable.”。来源存在不等于结论正确，重要决定仍须核对原文。

摘要卡片右上角的 Mock summary（转写为 Mock transcript）表示正在查看模拟结果。

### 7. 摘要失败与重试

摘要失败时会议状态为 Partial success，转写仍可阅读、回听和导出。点击 **Retry summary** 重新生成；转写更新后旧摘要过期，显示 **Regenerate summary**，旧引用不再显示。服务器未接入摘要服务时会提示 "Summary generation is not connected on this server yet."。

![摘要失败时转写仍可用](images/user-guide/06-summary-failed.png)

### 8. 导出

在右侧 **Export** 卡片选择 **Text** 或 **JSON**，再点击 **Download**。两种格式都包含说话人标签和发言文本，以及当前可用的完整摘要（要点、决定、行动项，负责人和期限有值时保留）；不包含时间、来源引用、ID、版本或模型信息。同一已知说话人的相邻片段合并，未知说话人保留为 Unknown speaker。当前摘要完成时自动附入，无需 Include summary 开关；摘要失败、过期或未完成时提示仅导出转写，不附旧摘要。遇到版本冲突时刷新页面后重新导出；若提示旧格式不支持，应更新并重启后端。

![导出卡片](images/user-guide/07-export.png)

### 9. 手机与窄屏

窄屏时页面变为单栏，录音信息和导出卡片排在整份转写之后；点击标题旁的 **Export** 按钮可直接跳到导出卡片。播放器同样固定在顶部。

![手机布局](images/user-guide/08-mobile.png)

系统设置为深色模式时网页自动使用深色主题；开启"减少动态效果"时关闭动画与平滑滚动。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 页面无法连接后端 | 检查后端进程、health 和前端代理端口 |
| 上传按钮不可用或选择文件后报错 | 检查格式（WAV/FLAC/MP3/M4A）、大小（≤200 MiB）；前端预检不通过不会上传 |
| 上传后音频准备失败 | 检查时长（≤60 分钟）、声道（1–2）和文件是否损坏；保留界面显示的 request_id 供排查 |
| 一直停在 queued/vad（Speech detection） | 普通模式不会继续推理；检查是否启用 `--model-services` 或 `MEETTRACE_MODEL_SERVICES=true`、模型准备及 health。模型模式也可能正在排队 |
| 点击某句不能播放 | 该句标为 No timing 且前文也无可靠片段可作为回听起点；或录音无法播放（播放器显示 "The recording cannot be played."） |
| 说话人标签看起来不对 | 标签由聚类得到，只在本录音内有效；带 Check speaker/Overlap 的地方最需要回听 |
| 摘要重试提示服务未连接 | 按摘要说明配置 provider 与服务端密钥，并用 `--summary-services` 或 `MEETTRACE_SUMMARY_SERVICES=true` 显式启用；检查摘要 health 后重试 |
| 显示 Mock transcript / Mock summary | 正在查看模拟结果，不作为准确率证据 |
| 摘要与原文不符 | 核对来源、保留错误条目及版本，记录到人工评估表 |
| 手机上找不到导出 | 点击标题旁的 Export 按钮 |

摘要密钥仅由服务端管理。配置变量、独立调用方式和预算限制见[摘要服务说明](../SystemCode/backend/meettrace_backend/summary/README.md)；VAD 权重与服务交接见[VAD 说明](../SystemCode/models/vad/README.md)；说话人模型与权重获取见[说话人模型说明](../SystemCode/models/speaker/README.md)。

## 验证边界

2026-10-28 当前前端已通过 111 项自动测试、TypeScript 检查、Vite 构建、ESLint 和契约检查；这些自动检查不替代模型准确率、摘要语义或目标环境浏览器验收。

2026-10-27 前端 lint、94 项自动测试和构建通过。B 在 Windows 上用无头 Edge 对本地走查数据做了浏览器检查（1440 px、390 px 与深色模式），覆盖上传等待、转写回听、筛选、摘要来源、摘要失败和导出；这些数据的词来自 AMI 参考文本，不等同于真实 ASR、真实摘要或 Linux 全流程验收。

2026-10-28 依赖维护后，`npm audit` 剩余 React Router 两项 moderate 公告，无 high/critical；当前为声明式 BrowserRouter、无 SSR/hydration，导航使用固定站内路径。不能把版本匹配直接等同于应用可利用，也不能宣称零风险；适用性与后续迁移边界见[前端说明](../SystemCode/frontend/README.md#依赖维护边界)。

多短样本真实模型与摘要功能已验证；广泛模型评价、完整会议摘要人工质量检查、跨平台安装复现和完整录屏仍待完成，按[评估清单](../Miscellaneous/C_EVALUATION_PLAN.md)记录。
