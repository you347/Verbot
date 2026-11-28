# H3A-P2 Python Job Manager 与 background 工具

## 前置

- H3A-P1 完成（`start_streaming_job`、`app/jobs/spool.py` 接口稳定）
- B25-02 完成并释放 `orchestrator.py` 写权限
- H3A-J 的 internal API 已实现（编码可先按契约，联调在 Gate）

## 目标

实现 Python 侧 Job Manager：提交、领取、心跳、取消、超时、结果上报、WS 提示；为 `code_exec/shell_exec` 增加显式 `background=true`，同步路径不变。

## 允许修改

- 新增 `ai-python/app/jobs/client.py`、`manager.py`、`context.py`
- `ai-python/app/core/config.py`（只加 §3.5 的 harness 字段）
- `ai-python/app/main.py`（只加 lifespan 启停）
- `ai-python/app/tools/exec_tools.py`（background 分支）
- `ai-python/app/tools/registry.py`（两个工具 schema 加 `background`）
- `ai-python/app/core/orchestrator.py`（仅：contextvar 注入、tool_call_id/user_id 传递、tool 参数类型）
- `ai-python/app/schemas/ws_events.py`（job_status/job_output_available/task_status）
- 测试：`ai-python/tests/test_harness_job_manager.py`、`test_harness_background_tool.py`、`test_ws_job_events.py`

## 禁止修改

- `sandbox/runner.py`、`app/jobs/spool.py`（H3A-P1）
- `contracts/**`、`backend-java/**`、`frontend/**`
- 不改同步工具的超时/返回形状/审批顺序

## 实现要求

### 1. 配置（字段名即 env 名）

按规划 §3.5 加：`harness_jobs_enabled`、`harness_spool_dir`、`harness_job_max_concurrent`、`harness_heartbeat_seconds`、`harness_output_*`、`harness_background_*`。默认全关。

### 2. 提交（工具 handler 内）

```text
background=true 且开关开：
  1) 从 contextvar 取 user_id/task_id/run_id/tool_call_id；
     缺失 → ToolResult(ok=False, error_code="background_context_missing")
  2) 计算 canonical_args_hash + idempotency_key（规划 §3.6）
  3) 调 Java internal create（幂等）；失败 → ok=False（message 可读）
  4) 写 spool `request.json`（含 tool/payload/timeout；权限仅服务账号可读）；
     写失败 → 尽力取消 Job，返回 ok=False
  5) 返回 ok=True, data={job_id,status,message:"命令已提交后台执行"}
background=true 且开关关：
  ToolResult(ok=False, error_code="harness_jobs_disabled", message=...)
background=false：
  原同步路径完全不变
```

`request.json` 是 3A 的重放真源：Java 不存参数。Job 被 claim 时读不到 → 报 `failed/JOB_REQUEST_MISSING`，不得猜测重跑。

### 3. Job Manager

- `start()`：仅开关开；启动 claim loop 与 atexit/stop。
- claim loop：仅当本地 active < `harness_job_max_concurrent`；`GET internal?state=queued&limit=10` 后逐个 `claim`；claim 成功即启动 `_run_job`。
- `_run_job`：
  1. 读 `request.json`；构造 `StreamingJobSpec`（含 `on_output` 回调）。
  2. `start_streaming_job`；立即发 `job_status(running)`。
  3. 心跳任务每 `HARNESS_HEARTBEAT_SECONDS`：PUT heartbeat；返回 `cancel_requested` → `handle.kill()`；确认→`cancelled`，未确认→`cancel_failed`；返回终态/租约过期→停止上报。
  4. 心跳携带 `container_name/stdout_bytes/stderr_bytes`。
  5. `on_output` 节流（≥0.5s 或 ≥64KB）发 `job_output_available`；`seq` 每 job/stream 单调。
  6. `wait` 到结束：exit_code=0→`succeeded`，否则 `failed`；超时先 kill，确认→`timed_out`，未确认→`unknown`（`KILL_UNCONFIRMED`）。
  7. PUT result；发 `job_status(terminal)`；异常只记录，不伪造成功。
- 关闭：停止 claim；对运行中 Job 尽力 kill，确认→`cancelled`，未确认→`unknown`；5s 超时后退出。
- 单 Job 异常不得杀死 loop；记录并使用退避。

### 4. Java internal client

- 复用 `internal_async_client` + `X-Internal-Key`；新 `HarnessJobClient`，超时 2-5s。
- GET/create/heartbeat/result/claim 可重试（create 靠幂等键；claim 依赖 Java 同 worker 幂等；result 终态幂等）；退避 1/3/9s；401/403/409 不重试。
- 不把命令、密钥写日志；只记 job_id/tool/state。

### 5. WS

- `WsMessageType` 加 `job_status/job_output_available/task_status`；builder 输出统一信封。
- 发送走 `get_connection_manager().send_to_user(user_id, message)`；失败只 WARN。
- `job_output_available` 只含 `{job_id,stream,offset,length,seq,final}`；正文走 HTTP。
- `task_status` 仅登记，3A 不发送。

### 6. orchestrator 最小改动

- 新增 `app/jobs/context.py`：`ToolCallContext(user_id,task_id,run_id,tool_call_id,step_order)` + ContextVar。
- 在 `_call_tool_handler_with_snapshot` 调用 handler 前 set/reset；增加 `user_id/tool_call_id` 参数，call site 传入。
- `_TOOL_PARAM_TYPES` 为两个工具加 `background: boolean`；`_build_tool_schemas` 能带出。
- 不改工具审批、计划门禁、超时、untrusted 包装顺序。

## 测试

- 提交：开关关显式失败；上下文缺失失败；幂等键稳定；request.json 写入/失败回滚。
- Manager：fake client + fake handle；claim→running→succeeded；exit!=0→failed；cancel_requested→kill；kill 失败→cancel_failed；超时 kill 确认→timed_out；未确认→unknown；request 缺失→failed。
- 工具：background 不占 sandbox semaphore、同步路径回归。
- WS：事件字段/枚举/seq 单调。
- 回归：`test_tool_kernel.py`、`test_run_lifecycle.py`、`test_health.py`、`test_ws_auth.py` 与 exec/runner 套件。

## 报告

`doc/电子规划/ag/report/H3A-P2-报告.md`：状态机、API 映射、测试原始输出、未实测（真实 Java 联调留给 Gate）、回滚开关。