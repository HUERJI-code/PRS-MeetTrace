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
