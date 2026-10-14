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
