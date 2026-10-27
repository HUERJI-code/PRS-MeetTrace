# MeetTrace 安装与用户指南

模型入口分为已发布默认 CLI 与 A 本地 turn/segment 候选。候选仅能在 A 已有本地实现工作区调用，普通克隆不含该代码；Dataset 输出不会自动显示于网页。 参见[处理路线、调用前提与验证边界](../Miscellaneous/A_PROCESSING_ROUTES.md)。

更新：2026-10-27。维护人：B（2026-10-27 起由 C 转来，B 同时负责网页与导出）。本指南对应当前开发版本，不代表完整系统验收完成。

## 当前可用范围

网页已提供上传、会议列表、处理进度、按话轮显示的转写与回听、Speaker 筛选、复核标记、摘要来源跳转、摘要重试和 TXT/JSON 导出。正常上传完成音频准备后仍停在 queued/vad；`processing_ready=false` 表示真实模型处理流程尚未接入，等待不会自动生成转写。显式模拟数据可用于界面联调，必须保留 Mock 标记。

A/B/C 的模型服务（ASR/对齐、说话人与转写合并、VAD 与摘要）已分别交付独立入口，整体接入由 A 负责；摘要供应商尚未确定，未进行真实 API 质量评估。

## 安装与启动

从仓库根目录运行。后端支持 Windows/Linux，项目基线 Python 3.11；前端使用 Node 22 和 npm。macOS 上的音频工作进程目前不受支持，不能据此平台宣称上传完整流程通过。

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

> 截图说明：除上传与等待页外，截图中的会议使用 AMI dev 会议 ES2011a/ES2011b 的真实录音，语音区间与说话人来自 C 的 TCN VAD 和 B 的微调说话人模型，但**词来自 AMI 人工参考文本而非 ASR**，摘要条目为界面示例脚本生成。截图只说明界面用法，不代表系统识别或摘要质量；会议标题中的 `[WALKTHROUGH]` 即此标记。

### 1. 上传录音

在 Meetings 页的 **Upload a recording** 中拖入或点击选择英文 WAV、FLAC、MP3、M4A 文件，可填写 Title（默认用文件名），再点击 **Upload**。上限为 200 MiB、60 分钟；支持 1–2 声道、8–96 kHz。上传进度条反映浏览器实际发送的字节；发送完成不等于处理完成，音频是否合法由后端解码检查。

顶部黄色提示 "Speech processing is not connected on this server yet" 表示服务器尚未接入真实模型，上传的录音会完成解码后排队等待。

![会议列表与上传](images/user-guide/01-meetings.png)

### 2. 查看处理状态

在 **Recent meetings** 点击记录进入会议页；刷新页面或重新打开浏览器后仍可从列表找到它。处理卡片按阶段显示（Upload → Audio preparation → Speech detection → Speech recognition → Word alignment → Speaker analysis → Transcript merge → Summary），进行中时自动更新，不显示虚构的百分比。失败的阶段显示红色并在顶部说明原因。

当前普通服务停在 Speech detection（queued/vad）并显示蓝色说明，这是尚未集成的预期状态，不是故障。Recording 卡片显示时长、文件、格式与源音频参数。

![等待模型处理](images/user-guide/02-waiting.png)

### 3. 阅读转写与回听

有转写后，主栏依次为摘要、播放器和转写，处理状态与录音信息移到右侧。

![会议页概览](images/user-guide/03-meeting.png)

- **话轮**：同一说话人的连续发言合成一段，左侧时间是这段话的开始时间。Speaker 标签（Speaker 1、Speaker 2…）只在本录音内有效，不代表真实姓名；颜色在转写、播放器时间轴和摘要来源中一致。
- **回听**：点击左侧时间从该段开头播放；点击段落中的任意一句，从这句的原录音时间开始播放（键盘可用 Tab 聚焦后按 Enter 或空格）。拖动文字选择不会触发跳转。
- **播放器**：滚动时固定在顶部。时间轴按说话人着色，点击或拖动可跳转；聚焦时间轴后，方向键移动 5 秒，PageUp/PageDown 移动 30 秒，Home/End 跳至首尾。
- **跟随**：播放中当前句子以说话人颜色高亮，段落左侧显示色条；**Follow playback** 开启时自动滚动到正在播放的位置，再次点击可关闭。

![按话轮显示的转写与复核标记](images/user-guide/04-transcript.png)

### 4. 复核标记

系统不会隐藏不确定的结果，需要人工核实的地方有两种显示方式：整段都适用的提示显示为说话人旁的徽章；只涉及其中几句的提示显示为这些词下方的虚线，鼠标悬停可看原因。

| 标记 | 含义 | 建议 |
| --- | --- | --- |
| Check speaker（琥珀色） | 说话人归属不确定，或无法判断是谁 | 回听确认是谁在说 |
| Unknown speaker（灰色说话人） | 这段话没有可靠的说话人 | 回听确认 |
| Uncertain | 说话人置信度偏低，但未要求复核 | 有疑问时回听 |
| Overlap（蓝色） | 多人同时说话，文字可能只归给其中一人 | 回听，注意被遮住的另一人 |
| No timing（灰色） | 这些词无法与音频对齐，没有可靠时间 | 无法点击回听，结合上下文核对 |
| Needs review | 因其它原因需要复核（例如时间只是粗略定位） | 回听核对文字和说话人 |

### 5. 筛选

- 点击说话人标签只看这些人的发言，可多选；**All speakers** 恢复全部。标签旁的时间是该说话人的总发言时长。
- **Needs review** 只列出需复核或无时间的句子，旁边数字是数量；可与说话人筛选叠加。筛选后每句通常单独成段，原因直接显示为徽章。筛选不会把原本不相邻的句子拼成一段。
- 筛选时播放器时间轴上被隐藏说话人的色块会变淡。

![只看需复核的内容](images/user-guide/05-needs-review.png)

### 6. 摘要与来源

摘要卡片列出 **Key points**、**Decisions**、**Action items**；负责人（Owner）和期限（Due）只在已知时显示，不会自动填写真实姓名。每条下方的按钮是来源句子，带说话人颜色和时间：点击后转写滚动到该句、居中标记并从该处播放；如果当前筛选隐藏了它，会先清除筛选；无时间的来源只定位文字。来源存在不等于结论正确，重要决定仍须核对原文。

摘要卡片右上角的 Mock summary（转写为 Mock transcript）表示正在查看模拟结果。

### 7. 摘要失败与重试

摘要失败时会议状态为 Partial success，转写仍可阅读、回听和导出。点击 **Retry summary** 重新生成；转写更新后旧摘要过期，显示 **Regenerate summary**，旧引用不再显示。服务器未接入摘要服务时会提示 "Summary generation is not connected on this server yet."。

![摘要失败时转写仍可用](images/user-guide/06-summary-failed.png)

### 8. 导出

在右侧 **Export** 卡片选择 **Text**（带时间、说话人和摘要来源的可读文本）或 **JSON**（完整结构化数据），再点击 **Download**。**Include summary** 仅在当前版本的摘要已完成时可选；摘要失败、过期或未完成时只导出转写，不附旧摘要。卡片底部显示导出的转写与摘要版本。遇到版本冲突提示时，刷新页面后重新导出。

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
| 一直停在 queued/vad（Speech detection） | 当前真实流程尚未接通；由 A 完成模型生命周期集成 |
| 点击某句不能播放 | 该句标为 No timing，没有可靠时间；或录音无法播放（播放器显示 "The recording cannot be played."） |
| 说话人标签看起来不对 | 标签由聚类得到，只在本录音内有效；带 Check speaker/Overlap 的地方最需要回听 |
| 摘要重试提示服务未连接 | 需要配置并注册摘要服务；仅设置环境变量不会自动接入 |
| 显示 Mock transcript / Mock summary | 正在查看模拟结果，不作为准确率证据 |
| 摘要与原文不符 | 核对来源、保留错误条目及版本，记录到人工评估表 |
| 手机上找不到导出 | 点击标题旁的 Export 按钮 |

摘要密钥仅由服务端管理。配置变量、独立调用方式和预算限制见[摘要服务说明](../SystemCode/backend/meettrace_backend/summary/README.md)；VAD 权重与服务交接见[VAD 说明](../SystemCode/models/vad/README.md)；说话人模型与权重获取见[说话人模型说明](../SystemCode/models/speaker/README.md)。

## 验证边界

2026-10-27 前端 lint、94 项自动测试和构建通过。B 在 Windows 上用无头 Edge 对本地走查数据做了浏览器检查（1440 px、390 px 与深色模式），覆盖上传等待、转写回听、筛选、摘要来源、摘要失败和导出；这些数据的词来自 AMI 参考文本，不等同于真实 ASR、真实摘要或 Linux 全流程验收。

`npm audit` 报告 10 项漏洞（2 low、2 moderate、4 high、2 critical）；其中进入运行时的是 react-router 依赖的 3 项 high，其余在开发与测试工具链。尚未逐项确认影响和升级，由 B 跟进；本次未改动锁文件。

真实模型摘要评估、跨平台安装复现和完整录屏仍待整合后完成，按[评估清单](../Miscellaneous/C_EVALUATION_PLAN.md)记录。
