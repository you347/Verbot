# P4-A · 唤醒兜底接通 + 守护工程化（AG-PY-WAKE）

- 依据：`P4落地设计.md` §2.1 / §2.2；`P4-P5-后期规划与问题清单-2026-10-31.md` P0-1、T39、T42
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 可写路径：`ai-python/app/services/wake.py`、`ai-python/app/wake_cli.py`、
  `ai-python/tests/test_wake*.py`、`scripts/wake-daemon.ps1`（新增）、
  `doc/电子规划/p4/唤醒守护运维.md`（新增）
- 禁止：`contracts/**`、`frontend/**`、`backend-java/**`、`database/**`、`.env.example`
- 交付物：`doc/电子规划/p4/report/P4-A-报告.md`

## 动作

1. `WAKE_FALLBACK_PATH` 改为 `/api/v1/internal/wake/execute`；同步修正模块内所有
   `/api/v1/callback/wake` 注释（至少 2 处）。
2. 新增**跨层契约测试**：解析 `contracts/openapi/java-api.yaml`，断言该路径存在；
   路径再漂移必须红。
3. `scripts/wake-daemon.ps1` 提供 `start / stop / status`，风格对齐 `scripts/stack.ps1`：
   pid 落 `.run/wake.pid`、日志落 `.run/logs/wake.*.log`；默认**不启用**，`start` 才监听。
4. 工程化：最小触发间隔、连续命中确认、静音阈值可配置；状态可见（监听中/已停止/麦克风占用）。
5. `唤醒守护运维.md`：启动/停止、隐私开关、与浏览器录音互斥、误唤醒处理、Windows 计划任务（默认关）。

## 验收

1. `pytest -q` = 基线 790 + 新增，0 failed，skipped 仍 3。
2. 真机：`stack.ps1 start -WithAi`；页面全关，说“你好沃博特，列出任务列表”，3 秒内
   `tasks` 新增 1 行且 `status` 非 `created`。
3. Java 停机再唤醒：日志出现可读“兜底失败（connect refused）”，不得静默。
4. `wake-daemon.ps1 status` 能区分监听中 / 已停止 / 麦克风占用。
5. 连续 10 句无关话：0 次建任务（或给出误触发计数与原因，不隐瞒）。

## 上报

- `X-Internal-Key` 两处不一致、`sounddevice` 无法枚举设备、Java 端点缺字段 → 停，上报。
- 不得改用浏览器方案替代“页面关闭也能唤醒”。
