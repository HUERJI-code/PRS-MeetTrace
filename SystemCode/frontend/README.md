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
