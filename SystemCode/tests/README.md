# 公共契约离线测试

`test_public_contracts.py`覆盖配置默认值与漂移、输入上限与严格类型、有限时间/成对空时间、原录音边界、ID/说话人、摘要来源与版本、静音/失败/部分成功和导出。schema 与模拟夹具必须与生成代码一致。

从仓库根目录安装 `SystemCode/backend/requirements-ci.txt` 后运行 `python -m pytest SystemCode/tests -q`。CI 以 Python3.11执行，测试不下载音频或模型、不调用 API。业务测试将在后续实现同步加入。

第2步新增test_backend_foundation.py：真实health/docs/OpenAPI、错误/脱敏/关联ID、启动配置、旧1.0.0结构hash和uvicorn进程跨cwd烟测。烟测仅绑定127.0.0.1并确保退出，测试专用路由不进入运行应用。Windows限制沙箱下asyncio的本地socketpair可能需本地网络执行权限。

第3步新增test_persistence.py，所有DB/bytes在tmp路径，包含并发恢复/版本冲突、真实坏schema CLI脱敏；health生命周期测试现在核验实际DB ready，并保留处理未实现标记。Windows无symlink权限时真实链接测试跳过，Linux CI运行。

第4步test_meetings_http.py覆盖真实multipart/ASGI接收限额与关闭、原子登记、snapshot/query/状态、原录音Range及错误/取消FD关闭、坏数据和真实服务上传/重启持久化。内部seed的结果明确is_demo，HTTP不自动生成mock处理结果。

第5步test_audio_preparation.py现场生成真实WAV/FLAC/MP3/M4A并运行实际PyAV子进程；覆盖时间/codec padding/编辑拒绝、降混、边界、失败cleanup、独立DB连接领取与恢复。默认CLI烟测改为真实WAV准备→重启复用normalized；旧synthetic HTTP fixture私下禁用runner保持明确模拟隔离。v1→v2迁移保留历史与失败rollback。Windows/Linux的Python3.11固定wheel解码测试不能缺codec skip；仅已有Windows无权限symlink测试可跳过。

第6步test_shared_ami_data.py使用原创现场生成XML/PCM，覆盖完整16场离线prepare/缓存恢复/validate、真跨cwd CLI、ID/namespace/href/漏标签、源nonlexical坏时间明确保留、官方split/物理参与者泄漏、下载hash/截断/取消/FD、ZIP路径/重复/特殊文件/炸弹/碰撞、index绑定/错置/时长，以及Windows junction拒绝。真实16场AMI已在本地单独核验，不进入CI；新增测试不获取外部数据或模型。

第7步test_pipeline.py覆盖六阶段契约/顺序/版本、空结果与故意失败、摘要单独retry/幂等、部分词对齐失败、跨对象坏输出不留checkpoint、协作式取消/deadline、事务bundle回滚、两连接互斥、并发旧摘要fencing、恢复与schema3升级rollback。真实跨cwd模拟CLI→现有run.py HTTP/Range→普通上传隔离→停服→摘要retry→重启查询只使用临时原创WAV；Windows终止精确测试进程树，服务日志写tmp并核验脱敏，所有HTTP调用有timeout。

第8步test_whisper_baseline.py新增独立ASR离线测试：原创PCM/stub覆盖严格配置、采样窗与原duration量化、下载完整性/恢复/取消/碰撞、文本归一化/编辑计数/corpus、无reference推理及取消无晚发布。仅依赖轻量RapidFuzz，不安装torch/模型、不联网。

第9步test_ctc_alignment.py用原创PCM/CTC logits/stub验证标准CTC与独立路径枚举oracle、重复字/稳定tie/float64累计、checkpoint重算、分窗RF网格、OOV/失败门槛、资源预检、版本/音频hash/取消/坏输出、跨cwd CLI预检、native metadata绑定且不读reference正文、部分失败无summary、immutable模型cache及真实内部pipeline发布failed词语义。CI不下载模型/AMI、不导入torch或用GPU。

test_window_alignment_comparison.py另有32项原创测试覆盖显式来源窗A/B实验：完整RF子集/跨界丢帧oracle、精确PCM/word offset与原轴、short/empty/OOV/repeat、global exact control、部分臂发布后取消无成功标记、预测/绑定/emissions完整性、参考发布前隔离、common/new/lost/真实pool/tail系统选择、HTML escape及跨cwd入口；保持v1默认代码和测试不变。

首轮微调test_whisper_finetune.py使用原创事件/scalar backend/NumPy与真实safetensors IO验证safe分窗、EOS/pad、token-weighted累积、取消/step失败、严格checkpoint/resume、新wrapper parity屏障、全部dev预测先于reference和smoke3同run续训/资源门槛；CI不导入真实torch或forward/GPU，新增轻量safetensors0.7.0。
