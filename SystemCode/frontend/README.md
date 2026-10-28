# React 前端

A 未发布的本地候选保持 TranscriptResult 形状，但只写 Dataset，网页不会自动显示。未来接入时，粗时间 needs_review 显示通用 “Needs review”，旧阶段列表尚未改线。 参见[处理路线、调用前提与验证边界](../../Miscellaneous/A_PROCESSING_ROUTES.md)。

负责人：B（2026-10-21 由 C 转来，见[分工表](../../Miscellaneous/TEAM_WORK_ALLOCATION.md)）。包含上传、会议列表、进度、Speaker 筛选、转写、播放器、摘要来源跳转、摘要重试和导出；模拟结果明确标为模拟。

采用 Node 22.12+、npm（CI 使用 Node 22）。首次实现提交匹配的 `package.json`、`package-lock.json`、测试与以下脚本：

```bash
npm ci
npm run lint
npm run test:ci
npm run build
```

`test:ci` 一次执行并退出；失败或零测试必须失败。服务端摘要密钥不进入前端。播放器时间使用原始录音秒数。

## 本地开发

技术栈：Vite 6.4、React 18、TypeScript（strict）、React Router 6；Vitest 5 + Testing Library（jsdom）；ESLint 9 flat config。界面文字使用英文。

```bash
cd SystemCode/frontend
npm ci
npm run dev        # http://localhost:5173，/api 代理到 http://127.0.0.1:8000
```

先按[后端说明](../backend/README.md)启动唯一的 FastAPI 后端；其它地址用环境变量 `MEETTRACE_BACKEND_URL` 指定。开发服务器代理同源 `/api/v1`，后端不需要 CORS。

`package-lock.json` 只解析到 `https://registry.npmjs.org/`。本机若配置了镜像源，更新依赖时显式加 `--registry=https://registry.npmjs.org/`，不要提交镜像地址。

## 契约类型与 API 客户端

`src/api/contracts.ts` 由 `npm run contracts` 从 `SystemCode/config/contracts.schema.json` 生成，不手改；测试会比对生成结果，后端 schema 变化而未重新生成时 `test:ci` 失败。`src/api/client.ts` 统一请求 `/api/v1`，把 `ErrorResponse` 转为带 `code`、HTTP 状态和 `request_id` 的 `ApiError`；另有前端自身的 `network_error`、`invalid_response`。界面只显示按错误码映射的英文提示，不展示原始异常。

用 A 的显式模拟数据联调（数据只写入 ignored `Dataset/demo/`）：

```powershell
python SystemCode/backend/run_pipeline_demo.py create --scenario success
$env:MEETTRACE_DATABASE_PATH='Dataset/demo/meettrace.sqlite3'
$env:MEETTRACE_STORAGE_PATH='Dataset/demo/meetings'
python SystemCode/backend/run.py --port 8000
```

Vite 默认只监听 `localhost`（Windows 上可能是 IPv6 `[::1]`），浏览器访问 `http://localhost:5173`。

## 设计规范

全站只用一套设计 token（`src/styles.css` 的 `:root`，含深色模式）：中性色、单一靛蓝强调色、柔和的状态色（success/warning/danger/info）、统一圆角/阴影/间距和本地打包的 Inter 字体。页面只用 `src/ui` 的共享组件（Button、Card、Badge、Banner、EmptyState、PageHeader、FadeIn）并只写布局，不自定颜色。图标统一用 lucide-react；动效只用 `FadeIn` 的短淡入，系统开启"减少动态效果"时自动关闭。新页面沿用这些组件，保持风格一致。

上传进度来自浏览器实测的已发送字节；处理阶段不显示百分比（后端未测量），只显示阶段列表与状态。

## 转写与回听

话轮内部按现有句末标点分成短句段；没有标点时，以约 240 字符为目标，优先回退到明确话语开头（如 So、But、And、The、Um），次选避免以 the、and、or 等功能词结尾的词边界；也参考 18 秒阅读跨度或真实相邻已对齐片段至少 1.5 秒的间隔（时间规则只在已有至少 60 字符时使用，避免碎片一词一行）。这是展示策略，不是语言学断句或重新对齐，不添加标点或改变原始转写。无时间片段不视为静音。单个来源片段含多句或过长时可显示为多个切片；每个切片仍使用同一原始 ID、完整起止时间和标记，点击均从该来源原起点回听；摘要来源定位第一个切片，播放高亮覆盖该来源的全部切片。导出保持原有行为。

每个发言片段悬停时显示自己的原录音起止时间（例如 `0:12.34–0:15.67`，四舍五入到百分之一秒），并保留不确定、重叠和需复核等原因；无可靠时间时显示 `No timing available`，不推测边界；若原转写顺序中存在前一个可靠已对齐片段，点击或键盘回听从该片段起点开始，悬停明确说明 `Approximate playback starts at the previous passage`。连续失败共用同一个前置起点，筛选不改变映射；开头没有前置起点的文字仍不可回听。相同说明通过 `aria-description` 提供给屏幕阅读器；片段原有的键盘回听和可访问名称保持不变。其它界面时间显示仍使用原来的整秒格式。

有转写版本后，会议页主栏显示播放器和转写，处理阶段移到侧栏；每个 `transcript_revision` 只请求一次转写，失败可重试，新版本会重置筛选与播放状态。

- 说话人颜色：8 个柔和色槽（`--spk-0`…`--spk-7`，含深色模式）按 `speakers` 顺序分配，超过 8 人循环；`speaker_id` 为空的片段归入灰色 "Unknown speaker"，不猜测身份。标签只在当前录音内有效。
- 播放器：`<audio>` 读取 `AudioRecord.audio_url`（原录音，浏览器用 Range 请求），时长取 `AudioRecord.duration_sec`。时间轴同时是按说话人着色的片段条和拖动/键盘（←/→ 5 秒、PageUp/PageDown 30 秒、Home/End）可用的进度条。
- 转写：同一说话人的连续片段合成一个话轮，只显示一次说话人和起始时间；片段仍是播放、高亮和摘要来源的单位，ID 与数据不变。点话轮时间从第一个有时间的片段播放，点话轮中任一片段（或聚焦后按 Enter/空格）从该片段的原录音秒数播放。播放中覆盖当前时间的片段高亮（区间 `[start_sec, end_sec)`，重叠时可多段同时高亮），话轮左侧显示说话人色条；"Follow playback" 开启时自动滚动。筛选后只有在完整转写中也相邻的片段才合并，不会把相隔很远的话拼在一起。片段的滚动留白避开固定的顶栏和播放器；点摘要来源时不会被播放跟随的滚动覆盖。
- 标记：`needs_review` 且说话人未知或 `uncertain` 时为 "Check speaker"，仅 `uncertain` 为 "Uncertain"，`overlap` 为 "Overlap"，无可靠时间为 "No timing"；有前置可靠片段时可近似回听。`needs_review` 但以上原因都不成立时（例如 A 粗时间片段）为通用 "Needs review"，不归咎于说话人。话轮内所有片段共有的标记显示为话轮标题旁的徽章；只涉及部分可靠对齐片段的标记显示为这些词的虚下划线（警告琥珀色、重叠蓝色，多个原因取最紧急的）；无可靠时间文字始终不显示虚下划线，其说话人/重叠原因仍可悬停查看、通过复核筛选和话轮共有徽章查看，原因在悬停提示和屏幕阅读器文本里，转写上方有一行说明。"Needs review" 筛选只显示需复核或无时间的片段，可与说话人筛选叠加；筛选后的单片段话轮直接在徽章里显示原因。

## 摘要与来源

摘要卡片位于播放器上方，只在有转写后出现；`summary_status=completed` 时按 `summary_revision` 请求一次摘要，其它状态不请求。

- 内容：Key points、Decisions、Action items 三节，空节不显示。Action item 的 `owner`、`due_date` 只在有值时显示，不补默认值。`model_version` 以 `mock-` 开头时显示 "Mock summary"（转写同理显示 "Mock transcript"）。
- 来源：点击摘要正文回听（也支持 Tab 后按 Enter 或空格），保留完整 source_segment_ids，从当前转写引用中选择可回听起点最早的片段（无可靠时间的来源沿用前一个可靠片段的起点，仍聚焦被引用的原文字并提示近似回听），沿用跳转播放、滚动和标记路径，被筛选隐藏时先清除筛选。不展示逐条引用时间按钮。没有可用前置起点和自身可靠时间，或引用缺失时禁用正文并提示 "No timed source available."；音频不可用时禁用并提示 "Recording unavailable."。
- 失败与过期：`failed` 显示 "Retry summary"，`stale` 或摘要绑定的 `transcript_revision` 与当前转写不同时显示 "Regenerate summary"，不再显示旧引用。重试按契约 `POST /summary/retry` 并带当前 `transcript_revision`，202 后恢复状态轮询。后端已注册该路由；未接摘要服务时返回 409 `result_not_ready`，界面显示 "Summary generation is not connected on this server yet."。连接到尚未注册该路由的旧后端时返回基础 404 `invalid_request`，界面显示 "Summary retry is not available on this server yet."，转写不受影响。

## 导出

有转写后侧栏显示导出卡片（窄屏单栏时它在整份转写之后，标题旁的 "Export" 按钮直接跳过去）：选择 Text 或 JSON，再点 Download。两种格式都只含说话人标签、发言文本及当前可用的完整摘要（Key points、Decisions、Action items，负责人/期限有值时保留），不含时间、引用、ID、版本或模型等技术信息。已知同一说话人的相邻片段合并，未知说话人各自保留为 Unknown speaker；不推断真实姓名。demo 下载仍明确注明 MOCK DATA。

请求显式带当前 `transcript_revision`；当前摘要已完成时自动带 `summary_revision`，无需勾选 Include summary。摘要失败、过期或未完成时清楚提示仅下载转写，不附旧摘要。新链接使用 `readable-v1-` 前缀；若运行中的旧后端返回旧格式链接，前端不下载，并提示重启后端以启用简洁导出。

`GET /export` 返回的 `download_url` 由浏览器以同源链接下载，文件名来自后端的 `Content-Disposition`。版本冲突（下载前转写或摘要已更新）提示重新加载页面；连到没有导出路由的旧后端（基础 404 `invalid_request`）时提示 "Export is not available on this server yet."。
## 依赖维护边界

2026-10-28：保持 React 18 与声明式 React Router 6，更新 Router 6.30.6、受支持的 Vite 6.4 安全分支及 Vitest 5.0.5。Vitest 5 要求 Node 22.12+；测试仍使用 jsdom，不开启 Vitest UI 或浏览器测试服务。ESLint 9.39.5 消除旧 plugin-kit 依赖告警；ESLint 9 已结束官方支持，后续升级 ESLint 10 需连同 lint 插件单独验证。

`npm audit` 仍报告 React Router 的两个 moderate 公告（含 react-router-dom 依赖汇总），不能将版本匹配等同于当前应用可利用：

- [SSR hydration constructor injection](https://github.com/remix-run/react-router/security/advisories/GHSA-337j-9hxr-rhxg)：公告明确声明式模式不受影响，本项目使用 BrowserRouter，无 SSR/hydration。
- [Untrusted path external redirect](https://github.com/remix-run/react-router/security/advisories/GHSA-wrjc-x8rr-h8h6)：当前导航目标为固定站内路径，会议 ID 先经 encodeURIComponent 后拼接；不得将不可信完整路径直接传给 Link 或 navigate。官方修复版本为 Router 7.18+，本次兼容维护保留 Router 6，后续迁移另行验证。

近似回听只共享播放起点，不延长任何片段区间；原始 ID、文本、说话人、标记、时间与阅读分句均保留。播放高亮、说话人时长和时间轴色条只使用真实有效的已对齐区间，不声称未知词有精确播放区间。
