# 共用后端：基础入口（第2步）

一套 `create_app()` FastAPI 工厂已实现健康检查、OpenAPI/文档、配置启动校验、公共错误响应、请求ID和日志。当前仅 `/api/v1/health`、`/docs`、`/openapi.json` 可用。SQLite/文件存储、上传/会议查询、音频解码、模型/摘要均未实现；规划接口不会返回模拟成功结果。

## 安装与启动

使用 Python **3.11+**。从仓库根创建项目环境（不安装到全局）：

```bash
python -m venv .venv
```

Windows PowerShell：

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r SystemCode/backend/requirements.txt
python SystemCode/backend/run.py
```

Linux/macOS 激活 `.venv/bin/activate` 后执行同一安装和启动命令。默认仅绑定 `127.0.0.1:8000`；`--port 8001` 可换本地端口，不提供外网绑定选项。按 Ctrl+C 停止。

- 健康检查：`http://127.0.0.1:8000/api/v1/health`
- Swagger UI：`http://127.0.0.1:8000/docs`
- 实际 OpenAPI：`http://127.0.0.1:8000/openapi.json`

健康检查返回 `backend=ready`、`processing_ready=false`，database/audio/vad/asr/speaker/summary 全为 `not_implemented`。这表示基础服务存活，不表示会议处理可用。文档 UI 的前端资源使用 FastAPI 默认 CDN；读取 `/openapi.json` 或 health 无需外网。

## 配置与日志

默认配置由源码路径定位[项目配置](../config/project.example.json)，与调用者 cwd 无关。入口脚本也可从其他目录用绝对路径运行。可选环境变量见[脱敏示例](.env.example)；不自动加载 `.env`。

```powershell
$env:MEETTRACE_CONFIG_PATH='SystemCode/config/project.example.json'
$env:MEETTRACE_LOG_LEVEL='INFO'
python SystemCode/backend/run.py
```

相对配置路径始终以仓库根解析，绝对路径也支持。日志级别只接受 DEBUG/INFO/WARNING/ERROR，缺省 INFO。空路径/非法级别、文件缺失/不可读、JSON或公共字段不合法都明确拒绝启动；错误只说明原因类别，不输出输入值、路径、秘密或堆栈。没有配置失败回退，也不创建数据库/文件存储。

每个 HTTP 请求响应带 `X-Request-ID`。唯一传入值为1–64字符，开头字母数字，后续字母数字/下划线/连字符则沿用；缺失、重复或不合法生成 `req_` 加32位随机十六进制。错误body的 request_id 与响应头一致。请求ID只用于关联日志，不代表认证或幂等。

应用每实例独立logger，不修改root logger；JSON日志含方法、匹配的路由模板、状态、耗时和request_id。未知路由使用 `<unmatched>`，避免把路径参数或查询凭据写入日志。日志不记录body/authorization/header全集/原始异常/堆栈。入口关闭Uvicorn默认access log（其包含查询字符串），服务器异常日志过滤为安全通用消息。嵌入其他ASGI服务器时须同样禁用原始URL access logs；标准受支持启动方式为本文件命令。

统一 ErrorResponse 用于422请求校验、HTTP异常（包括404/405）及500意外异常，不回显ValidationError中的input/body/ctx或HTTPException.detail。HTTP异常头按不区分大小写的白名单保留Allow、WWW-Authenticate、Proxy-Authenticate、Retry-After、Accept-Patch、Accept-Post、Cache-Control、Vary；其余头丢弃。原实体metadata（Content-Type/Length/Encoding/Range、ETag/Last-Modified等）及Transfer-Encoding/Trailer等framing不得沿用到新JSON错误body。JSONResponse决定正确JSON类型与字节长度，X-Request-ID由边界统一生成/覆盖。路由未实现返回404 invalid_request，不能误报为已经查询到会议。HTTP码保留真实语义。

意外异常在尚未开始响应时返回500。Starlette在生成500后会再次抛出原始异常，外层边界阻止其进入服务器的原始堆栈日志。已开始的流式响应/后台任务失败无法撤回先前状态；记录request_failed并传播安全异常，不伪装为任务完成。这不是处理工作流或任务队列实现。

## B/C 对接与验证

通过 `from meettrace_backend import create_app` 获取同一个应用，用 `app.include_router(router)` 注册后续路由，不另建应用。已验证配置位于 `app.state.public_config`，请求ID位于 `request.state.request_id`。探针/错误测试路由只存在tests。内部服务与生命周期资源等到对应模块实现。

公共 DTO 使用 `meettrace_contracts`；摘要调用 `validate_summary`，导出调用 `validate_export`。既有DTO/配置保持1.0.0；新增HealthResponse单独使用1.1.0，OpenAPI info.version=1.1.0。类型结构schema与Python跨对象校验边界见[契约](../../Miscellaneous/API_CONTRACT.md)。

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m pytest SystemCode/tests -q
# Set PYTHONPATH=SystemCode/backend in the current shell before regeneration.
python -m meettrace_contracts.schema
python -m meettrace_contracts.examples
```

测试保留83项第1步契约校验，新增基础HTTP/配置/日志/关联ID、既有1.0.0结构hash回归与真实uvicorn进程跨cwd烟测。测试只用127.0.0.1，烟测退出时停止子进程，不下载音频/模型、不调用收费 API。CI依赖包含固定runtime与TestClient依赖；不允许零测试。Windows沙箱若阻止asyncio本地socketpair，需要授予测试进程本地网络执行权限；临时目录不可写时把TEMP/TMP指向自己的可写目录。
