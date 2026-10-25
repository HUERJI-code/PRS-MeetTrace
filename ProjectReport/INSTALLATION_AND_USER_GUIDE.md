# MeetTrace 安装与用户指南

模型入口分为已发布默认 CLI 与 A 本地 turn/segment 候选。候选仅能在 A 已有本地实现工作区调用，普通克隆不含该代码；Dataset 输出不会自动显示于网页。 参见[处理路线、调用前提与验证边界](../Miscellaneous/A_PROCESSING_ROUTES.md)。

更新：2026-10-24。本指南对应当前开发版本，不代表完整系统验收完成。

## 当前可用范围

网页已提供上传、列表、转写回听、Speaker 筛选、摘要来源跳转及 TXT/JSON 导出。正常上传完成音频准备后仍停在 queued/vad；`processing_ready=false` 表示真实模型处理流程尚未接入，等待不会自动生成转写。显式模拟数据可用于界面联调，必须保留 Mock 标记。

C 的 VAD 与可配置摘要服务已独立实现；摘要供应商尚未确定，未进行真实 API 质量评估。整体接入由 A 负责，网页及导出由 B 负责，C 维护本指南与摘要评估。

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

`--demo-services` 显式提供模拟摘要重试。其它演示场景为 `silence`、`processing-failure`、`summary-failure`。这些场景验证状态和界面，不衡量模型准确率；普通上传也不会因此变成真实模型流程。结束演示后关闭终端，避免将演示环境变量带入普通服务。

## 网页操作

1. **上传**：在 Meetings 页选择 Upload a recording，拖入或选择英文 WAV、FLAC、MP3、M4A 文件，可填写 Title，然后点击 Upload。上限为 200 MiB、60 分钟；支持 1–2 声道、8–96 kHz。浏览器完成文件发送不等于后端处理完成，音频内容是否合法由后端解码检查。
2. **查看状态**：从 Recent meetings 打开记录；刷新后仍可从列表找到它。处理状态展示阶段，不显示虚构的模型处理百分比。当前普通服务停在 queued/vad 是尚未集成的预期状态。
3. **阅读与回听**：有转写后，点击片段或时间跳到原始录音并播放；Follow playback 可跟随播放滚动。Speaker 标签只在本录音内有效，不代表真实姓名。Unknown speaker、Check speaker、Uncertain 和 Overlap 提示需要回听核实。
4. **筛选**：使用说话人筛选和 Needs review 定位需复核内容。No timing 表示无可靠时间，不能点击回听。播放器方向键移动 5 秒，PageUp/PageDown 移动 30 秒，Home/End 跳至首尾。
5. **摘要溯源**：查看 Key points、Decisions、Action items；负责人和期限未知时不显示。点击来源按钮会定位转写并回听，必要时清除筛选；无时间来源只定位文字。来源存在不等于结论正确，重要决定仍须核对原文。
6. **摘要重试**：失败时点击 Retry summary，过期时点击 Regenerate summary。没有接入摘要服务时会提示不可用，已有转写仍能阅读和导出。新转写不得与旧摘要混用。
7. **导出**：在导出卡片选择 Text 或 JSON，再点 Download。Include summary 仅在当前版本摘要完成时可选；失败、过期或未完成时只能导出转写。遇到版本冲突提示，重新加载页面再导出。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 页面无法连接后端 | 检查后端进程、health 和前端代理端口 |
| 上传被拒绝或音频准备失败 | 检查大小、格式、声道和时长；保留 request_id 供排查 |
| 一直停在 queued/vad | 当前真实流程尚未接通；由 A 完成模型生命周期集成 |
| 摘要重试提示服务未连接 | 需要配置并注册摘要服务；仅设置环境变量不会自动接入 |
| 显示 Mock transcript / Mock summary | 正在查看模拟结果，不作为准确率证据 |
| 摘要与原文不符 | 核对来源、保留错误条目及版本，记录到人工评估表 |

摘要密钥仅由服务端管理。配置变量、独立调用方式和预算限制见[摘要服务说明](../SystemCode/backend/meettrace_backend/summary/README.md)；VAD 权重与服务交接见[VAD 说明](../SystemCode/models/vad/README.md)。

## 验证边界

2026-10-24 本地前端 lint、84 项自动测试和构建通过。测试使用模拟接口，不等同于真实浏览器、真实模型或 Windows/Linux 全流程验收。安装时依赖审计报告 10 项漏洞（2 low、2 moderate、4 high、2 critical），尚未逐项确认影响和修复，由 B 跟进；本次未自动升级锁文件。

真实模型摘要评估、跨平台安装复现、浏览器截图和完整录屏仍待联调，按[评估清单](../Miscellaneous/C_EVALUATION_PLAN.md)记录。
