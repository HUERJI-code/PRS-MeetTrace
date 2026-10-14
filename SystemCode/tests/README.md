# 公共契约离线测试

`test_public_contracts.py`覆盖配置默认值与漂移、输入上限与严格类型、有限时间/成对空时间、原录音边界、ID/说话人、摘要来源与版本、静音/失败/部分成功和导出。schema 与模拟夹具必须与生成代码一致。

从仓库根目录安装 `SystemCode/backend/requirements-ci.txt` 后运行 `python -m pytest SystemCode/tests -q`。CI 以 Python3.11执行，测试不下载音频或模型、不调用 API。业务测试将在后续实现同步加入。
