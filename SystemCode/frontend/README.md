# React 前端

C 负责上传、会议列表、进度、Speaker 筛选、转写、播放器、摘要来源跳转和导出。可以先使用明确标为模拟的响应开发，再接入真实接口。

采用 Node 22、npm。首次实现提交匹配的 `package.json`、`package-lock.json`、测试与以下脚本：

```bash
npm ci
npm run lint
npm run test:ci
npm run build
```

`test:ci` 一次执行并退出；失败或零测试必须失败。服务端摘要密钥不进入前端。播放器时间使用原始录音秒数。

## 本地开发

技术栈：Vite 6、React 18、TypeScript（strict）、React Router 6；Vitest 3 + Testing Library（jsdom）；ESLint 9 flat config。界面文字使用英文。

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

有转写版本后，会议页主栏显示播放器和转写，处理阶段移到侧栏；每个 `transcript_revision` 只请求一次转写，失败可重试，新版本会重置筛选与播放状态。

- 说话人颜色：8 个柔和色槽（`--spk-0`…`--spk-7`，含深色模式）按 `speakers` 顺序分配，超过 8 人循环；`speaker_id` 为空的片段归入灰色 "Unknown speaker"，不猜测身份。标签只在当前录音内有效。
- 播放器：`<audio>` 读取 `AudioRecord.audio_url`（原录音，浏览器用 Range 请求），时长取 `AudioRecord.duration_sec`。时间轴同时是按说话人着色的片段条和拖动/键盘（←/→ 5 秒、PageUp/PageDown 30 秒、Home/End）可用的进度条。
- 转写：点片段或其时间跳到原录音秒数并播放；播放中覆盖当前时间的片段高亮（区间 `[start_sec, end_sec)`，重叠时可多条同时高亮），"Follow playback" 开启时自动滚动。同一说话人的连续片段合并显示。
- 标记：`needs_review` 显示 "Check speaker"，仅 `uncertain` 显示 "Uncertain"，`overlap` 显示 "Overlap"，对齐失败（无时间）显示 "No timing" 且不可点击回听。"Needs review" 筛选只显示需复核或无时间的片段，可与说话人筛选叠加。
