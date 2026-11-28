# H3A-P2 报告 · Python Job Manager 与 background 工具

- 智能体：Python agent（H3A-P2）
- 卡：`doc/电子规划/ag/cards/H3A-P2-JOB-MANAGER.md`
- 规划：`doc/电子规划/ag/design/R-Batch3A-规划.md` §3（API/事件/WS/配置/幂等键/spool）
- 契约：`contracts/openapi/java-api.yaml` `InternalJob*`（H3A-C 冻结）、`contracts/ws/events.md` §5.12/§5.13/§5.14
- 前置：H3A-P1（spool/runner 冻结）、B25-02（orchestrator mandate 快照与 resume 复核）
- 基线：master `afbf8ed` + 未提交的 3A 并行卡工作区
- 日期：2026-11-28
- 结论：**已实现；开关默认关闭；同步 exec 路径/审批/超时/返回形状零行为变更；新增/回归测试全部通过；未 commit/push、未重启 8000、未修改 `.env`。**

---

## 0. 结论速览

| 项 | 结果 |
|---|---|
| 新增单测 | `test_harness_job_manager.py`(21) + `test_harness_background_tool.py`(7) + `test_ws_job_events.py`(6)：**34 passed** |
| 核心回归 | `test_tool_kernel/test_run_lifecycle/test_health/test_ws_auth`：**91 passed** |
| exec/runner 回归 | `test_sandbox_runner/test_v2b2_sync_offload/test_harness_runner_stream/test_harness_spool/test_tool_contract/test_config/test_mandate_enforcement`：**225 passed, 1 skipped** |
| orchestrator/WS 信封 | `test_orchestrator/test_v2a3_ws_envelope`：**45 passed** |
| 合并终跑 | 新增 + 核心 + exec/runner/spool/mandate 一次跑：**350 passed, 1 skipped** |
| 开关关闭 | `background=true` → `ToolResult(ok=False, error_code="harness_jobs_disabled")`，不静默改同步、不占信号量 |
| 同步路径 | 代码分支未动；仅新增关键字参数 `background=False`，返回形状不变（用例显式回归） |
| request.json | 原子写（temp + `os.replace`）、`0600`/目录 `0700`、命令原文不进日志；写失败 → claim 后按 `cancelled` 关账 |
| 幂等键 | `sha256(user_id|task_id|run_id|tool_call_id|tool|canonical_args_hash)`，同参重复提交稳定 |
| WS | 只发 `job_status`/`job_output_available`；`task_status` 仅登记；`send_to_user` 失败只 WARN |
| 禁止修改 | `sandbox/runner.py`、`app/jobs/spool.py`、`contracts/**`、`backend-java/**`、`frontend/**` 均未改 |
| 未实测 | 真实 Java internal API 联调、真实 Docker 后台 E2E、重启→unknown（留给 Gate 3A-D/G） |
| commit / push / 重启 | **均未执行** |

---

## 1. 交付范围

### 1.1 新增

- `ai-python/app/jobs/context.py` — `ToolCallContext` + ContextVar（set/reset/get/missing）
- `ai-python/app/jobs/client.py` — `HarnessJobClient`（内部 API、重试/超时、幂等键纯函数）
- `ai-python/app/jobs/manager.py` — 提交、claim loop、心跳/取消/超时/收口、request.json、WS
- `ai-python/tests/test_harness_job_manager.py`
- `ai-python/tests/test_harness_background_tool.py`
- `ai-python/tests/test_ws_job_events.py`
- 本报告

### 1.2 修改（均为卡片允许范围）

- `ai-python/app/core/config.py` — 只加 §3.5 的 10 个 `harness_*` 字段（默认全关）
- `ai-python/app/main.py` — lifespan：仅在 `harness_jobs_enabled=true` 时 start/stop；关闭不检查 spool
- `ai-python/app/tools/exec_tools.py` — `code_exec/shell_exec` 的 `background` 分支（同步路径不变）
- `ai-python/app/tools/registry.py` — 两个工具 schema 增加 `background`
- `ai-python/app/core/orchestrator.py` — 仅：contextvar set/reset、`user_id/run_id/tool_call_id` 传递、`background: boolean` 类型；未改审批/计划/untrusted 顺序与 B25-02 复核
- `ai-python/app/schemas/ws_events.py` — `job_status`/`job_output_available`/`task_status` 枚举与 builder

### 1.3 明确未动

- `sandbox/runner.py`、`app/jobs/spool.py`（H3A-P1 冻结）
- `contracts/**`、`backend-java/**`、`frontend/**`
- `ai-python/.env`；8000 服务未重启；未 commit/push

---

## 2. 状态机

### 2.1 Python 侧

```text
submit:
  disabled/上下文缺失/spool 不可用/create 失败 → ToolResult(ok=False, error_code=...)，不建 spool 文件
  create 成功 → 写 request.json → ok=True {job_id,status=queued,message}
  写 request 失败 → 尽力 claim+按 cancelled 关账 → ok=False(job_request_write_failed)

claim:
  queued --claim--> running（Java 单一事务；本地 _run_job 启动）

_run_job:
  request.json 缺失/非法/与账本不一致 → failed / JOB_REQUEST_MISSING（不猜、不重跑）
  start_streaming_job 异常（spool/docker） → failed / JOB_START_FAILED
  wait exit_code == 0 → succeeded
  wait exit_code != 0 → failed（error_message=进程退出码 N）
  heartbeat == cancel_requested:
      心跳先置 cancel_requested（普通终态让位，主 wait 最多等 30s 取消收口）
      kill 确认 → POST cancel(confirmed=true) → cancelled
      kill 未确认 → POST cancel(confirmed=false) → cancel_failed
      取消回报 HTTP 失败 → 本地 unknown / CANCEL_REPORT_FAILED（不写 result，交租约清扫）
  wait 超时（reader 未收口）:
      kill 确认 → PUT result timed_out / timed_out=true
      kill 未确认 → 本地 unknown / KILL_UNCONFIRMED（result API 不接受 unknown，不伪造写入）
  heartbeat 返回终态/unknown → 停止回写、尽力 kill、只发权威状态 WS
  heartbeat 401/403/404/409 或租约过期 → 停止回写（result 也跳过），Java 租约清扫 → unknown
  shutdown:
      handle 未启动 → PUT cancelled（未跑即取消）
      kill 确认 → PUT cancelled；未确认 → 本地 unknown / KILL_UNCONFIRMED；总预算 5s
  未知异常 → 尽力 kill → failed / JOB_EXECUTION_ERROR（不伪造成功）
```

Java 独占转移（Python 不实现）：`queued + 用户取消 → cancelled`、租约过期清扫 → `unknown`、fencing 旧 token 拒绝。

### 2.2 上报路径选择

| 场景 | Java 调用 | state |
|---|---|---|
| 正常结束/失败/超时确认 | `PUT /result` | `succeeded` / `failed` / `timed_out` |
| 取消请求（kill 已确认/未确认） | `POST /cancel` | `cancelled` / `cancel_failed` |
| 服务关闭 kill 确认 | `PUT /result`（cancelled=true） | `cancelled` |
| kill 未确认 / 心跳被拒 / 取消回报失败 | 不写 Java（租约清扫兜底） | 本地 `unknown` + WS 提示 |

---

## 3. API 映射（Python → Java）

| Python 调用点 | Java 内部 API | 关键字段 |
|---|---|---|
| `submit_background_job` | `POST /api/v1/internal/harness/jobs` | `task_id, run_id, tool, idempotency_key, args_hash, args_preview, timeout_seconds` |
| `JobManager._claim_once` | `GET .../jobs?state=queued&limit=10` | 稳定排序由 Java 保证 |
| `_try_claim` | `POST .../jobs/{job_id}/claim` | `{worker_id}`；409 → 跳过 |
| `_heartbeat_loop` | `PUT .../{job_id}/heartbeat` | `worker_id, fencing_token, container_name, stdout_bytes, stderr_bytes` |
| `_report_result` | `PUT .../{job_id}/result` | 终态 + `exit_code/timed_out/cancelled/truncated/bytes/error_code/error_message/spool_ref` |
| `_handle_cancel_requested` | `POST .../{job_id}/cancel` | `worker_id, fencing_token, confirmed, error_message?` |

客户端约束（`app/jobs/client.py`）：

- 复用 `app.core.http.internal_async_client`（`trust_env=False`）+ `X-Internal-Key`；
- 单请求超时 **3.0s**（2–5s 区间）；心跳只做 1 次重试（`HEARTBEAT_MAX_ATTEMPTS=2`），避免拖过租约；
- 重试：网络/429/5xx，退避 **1s/3s/9s**；**401/403/409 及其它 4xx 不重试**；
- 日志只含 `op/job_id/http_status/marker/error type`，不打印命令、请求体、内部密钥。

### 3.1 幂等键与 args_preview

```text
canonical_args_hash = sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")))
idempotency_key     = sha256(user_id | task_id | run_id | tool_call_id | tool | canonical_args_hash)
args_preview        = "<tool> <source|command>_len=N args_sha256=<前12位>"   # 不含命令原文
```

`background` 本身不参与 payload/哈希（同一命令同步/后台不改变身份）。

---

## 4. request.json（3A 重放真源）

```json
{
  "version": 1,
  "job_id": "<uuid>",
  "tool": "code_exec|shell_exec",
  "payload": {"source|command": "...", "workspace_path": "..."},
  "timeout_s": 900,
  "user_id": 7,
  "task_id": 42,
  "run_id": "...",
  "created_at": "2026-11-28T00:00:00.000Z"
}
```

- 路径：`{spool}/{user_id}/{task_id}/{job_id}/request.json`（`job_spool_paths`，仅数字 id+UUID）；
- 原子写：临时文件 + `os.replace`；文件 `0600`、Job 目录 `0700`（Windows chmod 语义有限，尽力）；
- **不打印**：写入/读取/上报日志均不含 payload 或命令原文；
- 失败回滚：写失败 → `claim`（拿 fencing）→ `PUT result state=cancelled, cancelled=true, error_code=JOB_REQUEST_WRITE_FAILED`；
- claim 时读不到 → `failed/JOB_REQUEST_MISSING`，**不猜测重跑**；文件与 claim 账本（job/user/task/tool）不一致同样按缺失处理。

提交顺序上，Python 在 `create` **之前**做 `ensure_spool_available`（fail-closed）：spool 根缺失时直接
`harness_spool_unavailable`，避免先建账本再回滚产生垃圾 Job；写入阶段的失败仍执行"尽力取消"。

---

## 5. WS

| 事件 | data 字段 | 发送时机 |
|---|---|---|
| `job_status` | `{job_id, task_id, state, exit_code?, error_code?, stdout_bytes, stderr_bytes}` | 启动后 `running`；终态 PUT/cancel 成功后；本地 unknown 兜底 |
| `job_output_available` | `{job_id, stream, offset, length, seq, final}` | reader 新字节，节流 ≥0.5s 或 ≥64KB；收口补发 `final=true` |
| `task_status` | 未定义（3B 冻结） | **3A 不发送**（仅 `WsMessageType` 登记） |

- 发送统一走 `get_connection_manager().send_to_user(user_id, message)`；异常只 WARN。
- `job_output_available.seq` 每 `job_id+stream` 进程内单调（加锁分配），与信封级 `seq`（按 stream_id）语义分离。
- `job_output_available` 无 `task_id` → 信封 `stream_id=global`，由 `stamp_user_stream` 改写为 `user:{id}`。
- 收口时若该流无待发字节则不发空事件（契约 `length>0`）；前端可轮询 HTTP 输出 API 取 EOF。

---

## 6. 配置（`app/core/config.py`，字段名即 env 名，默认全关）

| 字段 | 默认 | 用途 |
|---|---|---|
| `harness_jobs_enabled` | `false` | 总开关；关闭时 lifespan 不启动 Manager、`background=true` 显式失败 |
| `harness_spool_dir` | `../.run/harness-spool` | 相对 `ai-python/` 解析；与 Java 指向仓库 `.run/harness-spool` |
| `harness_job_max_concurrent` | `2` | 本地同时运行 Job 上限 |
| `harness_heartbeat_seconds` | `5` | 心跳/续租间隔 |
| `harness_output_max_bytes_per_stream` | `10485760` | 随契约登记（执行配额由 H3A-P1 runner 冻结常量 + Java 治理） |
| `harness_output_max_bytes_per_job` | `20971520` | 同上 |
| `harness_output_max_api_bytes` | `65536` | Java 输出 API 单次上限（随契约登记） |
| `harness_output_retention_hours` | `24` | Java 清理周期（随契约登记） |
| `harness_background_default_timeout_seconds` | `900` | 后台默认超时 |
| `harness_background_max_timeout_seconds` | `3600` | 后台硬上限（与 runner 3600 取严） |

`HARNESS_OUTPUT_*` 的 Python 字段不改变 runner 的 10MB/20MB 冻结配额（H3A-P1 不允许在调用侧放宽）。

部署提醒：`harness_spool_dir` 必须**预先存在且可写**（H3A-P1 `ensure_spool_available` 不自动建根，
fail-closed）。本机联调前需创建 `仓库根/.run/harness-spool`，Java/Python 指向同一目录。

---

## 7. orchestrator 最小改动

- `_call_tool_handler_with_snapshot` 新增 `run_id/user_id/tool_call_id` 参数；仅用 `try/finally` 在
  `run_handler_with_timeout` 前后 set/reset `ToolCallContext`（`task_id is not None` 时）。
- 两个 call site 传入 `run_id=step_run_id`、`user_id=state["user_id"]`、`tool_call_id=tool_call_id`。
- `_TOOL_PARAM_TYPES` 为 `code_exec/shell_exec` 加 `background: boolean`（`_build_tool_schemas` 自动带出）。
- `_revalidate_resume_mandate`、审批/计划门禁/超时/untrusted 包装顺序**未改动**；B25-02 回归 225 项含 mandate 全部通过。

---

## 8. 测试原始输出

命令（工作目录 `ai-python`，Python 3.14.7 / pytest 9.2.0）：

```powershell
py -3.14 -m pytest tests/test_harness_job_manager.py tests/test_harness_background_tool.py tests/test_ws_job_events.py -v
py -3.14 -m pytest tests/test_tool_kernel.py tests/test_run_lifecycle.py tests/test_health.py tests/test_ws_auth.py -v
py -3.14 -m pytest tests/test_sandbox_runner.py tests/test_v2b2_sync_offload.py tests/test_harness_runner_stream.py tests/test_harness_spool.py tests/test_tool_contract.py tests/test_config.py tests/test_mandate_enforcement.py -v
py -3.14 -m pytest tests/test_orchestrator.py tests/test_v2a3_ws_envelope.py -q
```

原始日志（含逐用例 PASSED 行）：

```text
.run/h3a-p2-new-tests.log
.run/h3a-p2-regression-core.log
.run/h3a-p2-regression-exec.log
.run/h3a-p2-regression-orchestrator.log
.run/h3a-p2-final.log
```

### 8.1 新增测试（逐用例）

```text
platform win32 -- Python 3.14.7, pytest-9.2.0, pluggy-1.7.0
tests/test_harness_job_manager.py::TestSubmit::test_disabled_switch_returns_explicit_failure PASSED
tests/test_harness_job_manager.py::TestSubmit::test_context_missing_fails_without_create PASSED
tests/test_harness_job_manager.py::TestSubmit::test_idempotency_key_is_stable PASSED
tests/test_harness_job_manager.py::TestSubmit::test_timeout_is_clamped_to_max PASSED
tests/test_harness_job_manager.py::TestSubmit::test_request_write_failure_rolls_back_job PASSED
tests/test_harness_job_manager.py::TestSubmit::test_spool_unavailable_fails_closed PASSED
tests/test_harness_job_manager.py::TestRunLifecycle::test_claim_running_succeeded PASSED
tests/test_harness_job_manager.py::TestRunLifecycle::test_nonzero_exit_reports_failed PASSED
tests/test_harness_job_manager.py::TestRunLifecycle::test_missing_request_reports_failed_without_start PASSED
tests/test_harness_job_manager.py::TestRunLifecycle::test_start_failure_reports_failed PASSED
tests/test_harness_job_manager.py::TestCancel::test_cancel_requested_kills_and_confirms PASSED
tests/test_harness_job_manager.py::TestCancel::test_heartbeat_cancel_wins_over_normal_finish PASSED
tests/test_harness_job_manager.py::TestCancel::test_kill_unconfirmed_reports_cancel_failed PASSED
tests/test_harness_job_manager.py::TestTimeout::test_timeout_kill_confirmed_reports_timed_out PASSED
tests/test_harness_job_manager.py::TestTimeout::test_timeout_kill_unconfirmed_reports_unknown PASSED
tests/test_harness_job_manager.py::TestOutputEvents::test_seq_monotonic_per_job_stream_and_fields PASSED
tests/test_harness_job_manager.py::TestLoopResilience::test_start_disabled_returns_false_without_spool_check PASSED
tests/test_harness_job_manager.py::TestLoopResilience::test_claim_loop_survives_list_error PASSED
tests/test_harness_job_manager.py::TestWsFailure::test_ws_send_failure_only_warns PASSED
tests/test_harness_job_manager.py::test_background_submission_shape PASSED
tests/test_harness_job_manager.py::test_clear_context_between_cases PASSED
tests/test_harness_background_tool.py::test_background_disabled_by_switch PASSED
tests/test_harness_background_tool.py::test_background_context_missing PASSED
tests/test_harness_background_tool.py::test_background_submit_skips_semaphore PASSED
tests/test_harness_background_tool.py::test_shell_background_uses_wrapped_command PASSED
tests/test_harness_background_tool.py::test_background_spool_unavailable PASSED
tests/test_harness_background_tool.py::test_sync_path_unchanged PASSED
tests/test_harness_background_tool.py::test_schema_exposes_background_boolean PASSED
tests/test_ws_job_events.py::test_message_types_registered PASSED
tests/test_ws_job_events.py::test_job_status_fields PASSED
tests/test_ws_job_events.py::test_job_status_rejects_unknown_state PASSED
tests/test_ws_job_events.py::test_job_output_available_fields PASSED
tests/test_ws_job_events.py::test_job_output_available_validation PASSED
tests/test_ws_job_events.py::test_task_status_is_registered_but_not_sent PASSED
======================= 34 passed, 13 warnings in 2.42s =======================
```

### 8.2 核心回归

```text
tests/test_tool_kernel.py ... tests/test_run_lifecycle.py ... tests/test_health.py ... tests/test_ws_auth.py
======================= 91 passed, 15 warnings in 3.06s =======================
```

### 8.3 exec / runner / spool / mandate 回归

```text
tests/test_sandbox_runner.py tests/test_v2b2_sync_offload.py tests/test_harness_runner_stream.py
tests/test_harness_spool.py tests/test_tool_contract.py tests/test_config.py tests/test_mandate_enforcement.py
================= 225 passed, 1 skipped, 13 warnings in 9.39s =================
```

（1 skipped = H3A-P1 既有 POSIX 只读目录用例，Windows 跳过，非本卡引入。）

### 8.4 orchestrator / WS 信封回归

```text
tests/test_orchestrator.py tests/test_v2a3_ws_envelope.py
45 passed, 15 warnings in 56.35s
```

### 8.5 合并终跑

```text
py -3.14 -m pytest tests/test_harness_job_manager.py tests/test_harness_background_tool.py \
  tests/test_ws_job_events.py tests/test_tool_kernel.py tests/test_run_lifecycle.py \
  tests/test_health.py tests/test_ws_auth.py tests/test_sandbox_runner.py \
  tests/test_v2b2_sync_offload.py tests/test_harness_runner_stream.py tests/test_harness_spool.py \
  tests/test_tool_contract.py tests/test_config.py tests/test_mandate_enforcement.py -q
================= 350 passed, 1 skipped, 15 warnings in 13.06s =================
```

---

## 9. 未实测（如实声明）

1. **真实 Java internal API 联调**：本卡用 fake client 验证客户端请求形状/重试/状态机；未对
   8082 上的真实 `InternalJob*` 端点发请求（H3A-J 属另一泳道，Gate 3A-B/D 联调）。
2. **真实 Docker 后台 Job E2E**：未启动真实容器走 submit→claim→心跳→输出→取消/超时；
   单测以 fake handle 替换 runner。runner 自身的真实 Docker 用例由 H3A-P1 覆盖。
3. **真实 WS 客户端接收**：只验证 builder 字段/枚举与 send 失败降级；未起前端消费新事件。
4. **重启→30s unknown**：由 Java 租约清扫实现（H3A-J / Gate 3A-D），Python 侧只保证停止旧 token 写入。
5. **Windows 文件 ACL**：`chmod 0600/0700` 在 Windows 语义有限；Linux 部署按 POSIX 权限生效。
6. **公共输出 HTTP 游标**：由 Java 直接读 spool 提供（本卡不发正文）。

已知窗口（按卡设计接受）：`create` 成功到 `request.json` 落盘之间有毫秒级窗口；若 claim loop
恰好在此刻领走该 Job，会按 `failed/JOB_REQUEST_MISSING` 收口（不猜测重跑），模型可用新的
`tool_call_id` 重新提交。E2E 若复现率异常，3B 可在提交侧加"参数就绪"标记再允许 claim。

---

## 10. 回滚

1. 开关：`HARNESS_JOBS_ENABLED=false`（默认）→ lifespan 不启动 Manager、不检查 spool；
   `background=true` 返回显式 `harness_jobs_disabled`；同步 `code_exec/shell_exec` 完全不受影响。
2. 代码：删除 `app/jobs/{context,client,manager}.py` 与三个测试文件；
   还原 `config.py/main.py/exec_tools.py/registry.py/orchestrator.py/ws_events.py` 中本卡新增块
   （orchestrator 仅删除 context 注入/参数传递/`background` 类型三项）。
3. 数据：本卡不建表、不改契约、不改前端；停用后 Java `harness_jobs` 中已建 Job 需人工/Java 侧取消
   （queued 不会被执行），运行中容器随进程退出由 stop 尽力 kill；未确认的由租约清扫为 unknown。
4. 风险：关闭开关前若仍有运行中 Job，先让服务正常 shutdown（5s 预算）再关，避免遗留容器。

---

## 11. 附：卡片自检清单

- [x] `background=true` 且开关关 → 显式失败（不静默同步）
- [x] 上下文缺失 → `background_context_missing`
- [x] 规范幂等键（含 tool_call_id）
- [x] request.json 原子写/权限/不含日志；写失败尽力取消
- [x] claim 时 request 缺失 → `failed/JOB_REQUEST_MISSING`，不猜测重跑
- [x] claim loop 本地并发上限；单 Job 异常/单轮异常不拖垮 loop（退避）
- [x] 心跳携带 container_name/bytes；cancel_requested→kill；确认→cancelled/未确认→cancel_failed
- [x] wait：0→succeeded、非 0→failed；超时 kill 确认→timed_out、未确认→unknown/KILL_UNCONFIRMED
- [x] 终态 PUT result + WS job_status（WS 失败只 WARN）
- [x] 关闭 5s 预算；确认→cancelled、未确认→unknown
- [x] Java client 复用内部客户端与 X-Internal-Key；3s 超时；1/3/9 退避；401/403/409 不重试
- [x] `background` 不占 sandbox semaphore；同步回归
- [x] WS 字段白名单与 seq 单调；task_status 仅登记
- [x] 未改 runner/spool/contracts/backend-java/frontend；未动 `.env`；未重启 8000