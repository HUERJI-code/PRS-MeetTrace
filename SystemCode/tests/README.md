# 应用测试

首次 Python 实现时增加 pytest 测试，按 `backend/`、`asr/`、`speaker/`、`vad/` 等模块组织。测试文件使用 `test_*.py` 或 `*_test.py`，覆盖接口与关键时间映射、版本、错误行为。

前端测试放在前端代码附近，由 `npm run test:ci` 执行。模型和外部 API 用小样例或明确的测试替身；不依赖大数据、GPU、个人路径或真实密钥。

CI 基础设施测试已经位于 `.github/scripts/test_*.py`。应用目录当前没有实现，因此应用 CI 项显示 skipped；这不等于模型或应用测试通过。
