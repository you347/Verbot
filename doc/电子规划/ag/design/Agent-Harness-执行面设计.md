# Agent Harness 执行面设计

- 日期：2026-11-27
- 代码基线：`79575f4`
- 状态：设计定稿，待按 Phase 0 → Phase 4 实施
- 范围：Python 执行面、Java 控制面、MySQL 状态、Docker 沙箱、共享输出 spool、前端 Job 交互
- 不在范围：产品 UI 视觉改版、模型选型、提示词策略、语音链路、工作区产品形态

---

## 1. 背景与现状结论

### 1.1 审计结论

当前项目已经具备一部分 Agent Harness 能力，但尚未形成完整的执行面：

| 能力 | 当前状态 | 事实 |
|---|---|---|
| 任务运行态管理 | 有 | Java `task_runs` 是运行态真源，具备 run、心跳、并发槽、失联收口 |
| 沙箱进程管理 | 部分 | Docker 容器有唯一名称、超时 kill、取消登记；MCP stdio 有子进程 terminate/kill |
| 长命令后台化 | 部分 | 已通过 `asyncio.to_thread` 避免阻塞事件循环，但工具仍等待命令结束或 120 秒超时 |
| 输出长度限制 | 部分 | stdout/stderr 返回前截断到 20,000 字符，但执行期间先被 `capture_output=True` 完整缓冲 |
| 流式输出与背压 | 无 | 没有逐 chunk 消费 stdout/stderr，没有环形缓冲或自动落盘 |
| 工具级自动重试 | 无 | handler 直接调用；普通异常向上终止任务 |
| 任务级自动重试 | 无 | `/retry` 是人工入口；watchdog 只标记 error |
| 崩溃恢复 | 部分 | 有 checkpointer、面包屑、run 心跳；`resume` 不落 Effect，跨重启不自动续跑 |
| 语义缓存 | 无 | 只有模型客户端/配置实例缓存；`cache_hits` 生产路径未赋值，Java 默认写 0 |
| 上下文压缩 | 有 | ToolMessage 折叠、上下文水位、工具结果账本已实现 |

### 1.2 关键证据

- 沙箱线程卸载、并发信号量、取消：`ai-python/app/tools/exec_tools.py:18-25`
- 同步 runner 的完整输出捕获：`ai-python/sandbox/runner.py:338-395`
- 20,000 字符返回上限：`ai-python/sandbox/runner.py:68-69`
- 工具 handler 无重试：`ai-python/app/core/orchestrator.py:2844-2936`
- 只有路径越界异常回灌模型：`ai-python/app/core/orchestrator.py:4528`
- LLM `max_retries=2`：`ai-python/app/core/llm.py:70-73`
- 回调 1 次首发 + 3 次重试：`ai-python/app/services/java_callback.py:78-83,260`
- Effect 默认 3 次失败、1/3/9 秒退避：`ai-python/app/core/effects.py:209-224`
- Effect `resume` 不重放：`ai-python/app/core/effects.py:51-53`
- `task_runs` 为运行态真源：`backend-java/src/main/java/com/verbot/task/service/TaskRunService.java:24-38`
- Java 并发槽默认全局 12、单用户 3：`backend-java/src/main/java/com/verbot/task/service/TaskDispatchLimiter.java:93-100`
- `cache_hits` 空值默认写 0：`backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java:1059`

### 1.3 设计必须解决的连带问题

1. 主图 `thread_id` 直接使用 `session_id`，同一 Session 的多个任务共享 checkpoint。
2. `task_steps` 没有 `run_id`，重试时会覆盖上一 attempt 的同序号步骤。
3. `EffectQueue.mark_dead` 缺少 owner/fencing 守卫，旧 worker 可能误标新 worker 的记录。
4. Java stop 是 best-effort，Task DB 的 `cancelled` 不等于子进程已安全终止。
5. `ToolResult(ok=False)` 回灌模型时只保留 `message`，结构化 `data` 会丢失。
6. 前端 Dashboard 的 4 秒轮询没有 in-flight 守卫，慢请求可能重叠。
7. Output 列表 API 不支持 `task_id/job_id`，前端只拉前 100 条后浏览器过滤。
8. 主 ReAct 路径直接调用 `build_chat_model`，没有经过现有客户端实例缓存。

---

## 2. 目标与非目标

### 2.1 目标

1. 建立真正的后台 Job 生命周期：提交、领取、运行、心跳、取消、终态、对账。
2. 将 stdout/stderr 变为有界流，执行期间内存不随输出线性增长。
3. 为工具调用建立持久幂等账本，明确哪些错误可以重试。
4. 在状态完整、副作用可判定时提供有限自动恢复。
5. 建立 prompt cache 与工具结果缓存的真实指标和命中闭环。
6. 前端能够展示增量输出、真实取消状态、重试结果和缓存指标。
7. 保持现有同步工具调用、Docker 隔离、审批、限流和回调契约兼容。

### 2.2 非目标

1. 不引入 Kubernetes、Argo 或独立消息队列。
2. 不把 Effect Queue 改造成通用 Job 执行器。
3. 不把 stdout/stderr 正文放入 canonical events。
4. 不缓存任何副作用工具。
5. 不自动重试 shell 命令、delegate 或未知结果的 MCP 写操作。
6. 不在缺少共享 spool/checkpointer 时宣称支持跨 worker 自动恢复。
7. 不在本阶段接入 `web_scrape` 的渲染型 `run_net_python` 分支。
8. 不修改模型选型、提示词策略和产品视觉体系。

---

## 3. 总体架构

### 3.1 分层

| 层 | 职责 | 技术选择 |
|---|---|---|
| 控制面 | Job、工具执行、重试、恢复、租约、fencing 的真源 | Java + MySQL |
| 执行面 | 领取 Job、运行 Docker、读取输出、取消、心跳 | Python asyncio + Docker CLI |
| 数据面 | stdout/stderr 有界落盘、游标读取、配额与清理 | 独立共享 spool 卷 |
| 交互面 | Job 状态、增量输出、取消、重试、缓存指标 | Vue JobStore + WS 提示 + HTTP 游标拉取 |

### 3.2 数据流

1. 模型调用 `code_exec` 或 `shell_exec`，显式传 `background=true`。
2. Python 工具层生成稳定幂等键，调用 Java 内部 API 创建 `harness_job`。
3. Java 事务写入 Job，状态为 `queued`，返回 `job_id`。
4. Python Job Manager 领取 Job，获得 `fencing_token`，启动异步 Docker 子进程。
5. Docker stdout/stderr 由两个 reader 持续 drain，经有界队列写入共享 spool。
6. Python 定时向 Java 心跳；reader 每次落盘后更新输出字节数。
7. Java 将 Job 状态变化投影为 canonical event，并通过 WS 通知前端。
8. 前端收到 WS 提示后，通过 HTTP cursor API 拉取增量输出。
9. 命令结束后，Python 上报 exit code、超时、取消、截断和输出元数据。
10. Java 将 Job 收口为终态；Task/Run 根据结果继续或结束。

### 3.3 与现有 WB-4 Jobs/Scheduler 的关系

现有 WB-4 的 “Jobs” 是 `scheduled_tasks` 定时派发，不是命令执行 Job。

本设计新增的 `harness_jobs` 是命令执行账本，两者不合并：

- `scheduled_tasks`：什么时候触发一个任务。
- `task_runs`：一次任务 attempt。
- `harness_jobs`：一次后台命令执行。
- `tool_executions`：一次逻辑工具调用及其重试。

---

## 4. 后台 Job 设计

### 4.1 Job 状态机

```text
queued → running → succeeded
                 → failed
                 → timed_out
                 → unknown

running → cancel_requested → cancelled
                          → cancel_failed
```

状态定义：

| 状态 | 含义 | 是否终态 |
|---|---|---|
| `queued` | 已持久化，等待 worker 领取 | 否 |
| `running` | worker 已 claim，容器正在运行 | 否 |
| `cancel_requested` | 已请求取消，等待 kill 确认 | 否 |
| `succeeded` | exit code 0，输出已完整落盘 | 是 |
| `failed` | 非零退出或明确执行失败 | 是 |
| `timed_out` | 超时并已确认 kill | 是 |
| `cancelled` | 已确认容器终止 | 是 |
| `cancel_failed` | 取消请求失败，终止未确认 | 是 |
| `unknown` | worker 失联，执行结果不可判定 | 否，需对账 |

约束：

- 终态不可逆。
- `unknown` 不能自动转成 `failed` 后重跑。
- 每次 claim 生成新的 `fencing_token`。
- 心跳、完成、取消必须携带 token；旧 worker 的迟到写入拒绝。
- 对外只暴露 `job_id`，不暴露容器名、宿主路径或 spool 路径。

### 4.2 工具层接入

修改 `ai-python/app/tools/exec_tools.py`：

```text
code_exec(..., background: bool = false)
shell_exec(..., background: bool = false)
```

- `background=false`：完全保留现有 `_run_sandbox()` 同步路径和 `ToolResult` 形状。
- `background=true`：创建 Job 后立即返回。

后台提交成功响应：

```json
{
  "ok": true,
  "data": {
    "job_id": "uuid",
    "status": "queued",
    "message": "命令已提交后台执行"
  }
}
```

后台提交失败响应必须把可读原因放入 `message`，因为当前编排器会丢弃 `ok=false` 的 `data`。Phase 0 同时修正 `_tool_result_to_content`，保留结构化错误码，避免后续接口继续依赖 message 传参。

### 4.3 超时契约

- 同步命令：保持 120 秒不变。
- 后台命令：默认 900 秒，单 Job 硬上限 3600 秒。
- Docker 隔离参数不变：断网、256MB、0.5 CPU、只读 workspace、output RW、UID/GID 1000、只读根文件系统、tmpfs。
- 超时必须真实 `docker kill`，不能只改数据库状态。
- 后台超时属于独立安全契约，实施前写入 ADR；未批准前后台 Job 仍使用 120 秒。

### 4.4 并发与队列

Job 使用独立并发额度，避免与 Task 并发槽形成嵌套死锁：

| 维度 | 默认值 |
|---|---|
| 全局 running Job | 8 |
| 单用户 running Job | 2 |
| 单 Run running Job | 2 |
| 单用户 queued Job | 20 |
| Python 进程内 Semaphore | 2，作为第二道本地保护 |

Java claim 事务锁全局 scope 行，检查 running 数；超限保持 `queued`。Python 进程内 Semaphore 继续保护单机 Docker CLI 并发。

---

## 5. 有界流式输出

### 5.1 执行期读取

每个 Job 启动两个独立 reader：

```text
container stdout → bounded queue → spool/stdout.log
container stderr → bounded queue → spool/stderr.log
```

实现要求：

- 使用异步子进程或 `Popen` + reader 线程，不再使用 `subprocess.run(capture_output=True)`。
- 单次读取不超过 64KB。
- reader 与 writer 之间有界队列，默认 256KB。
- 磁盘慢时反压容器管道，避免无界内存。
- stdout/stderr 分开存储，不伪造跨流顺序。
- 达到配额后继续 drain 并丢弃 excess，避免容器因管道写满而卡死。
- 丢弃必须设置 `truncated=true`，禁止静默截断。

### 5.2 输出配额

| 项目 | 默认值 |
|---|---|
| 单流硬配额 | 10MB |
| 单 Job 总硬配额 | 20MB |
| 终态保留期 | 24 小时 |
| 单次 API 最大返回 | 64KB |
| spool 总配额告警阈值 | 80% |

### 5.3 spool 隔离

输出不得放在当前 `/output` 挂载目录下。当前执行容器可写整个 `sandbox_output_path`，若 spool 位于其中，容器可能读取或篡改其他 Job 的日志。

采用独立共享卷：

```text
/shared/verbot-harness-spool/{user_id}/{task_id}/{job_id}/stdout.log
/shared/verbot-harness-spool/{user_id}/{task_id}/{job_id}/stderr.log
```

约束：

- 所有 Python worker 挂载同一共享卷。
- spool 卷不可用时，后台 Job fail-closed。
- API 只返回脱敏文本，不返回宿主路径。
- 文件权限仅允许服务账号读写。
- 终态后由清理任务按保留期删除。

### 5.4 游标 API

```text
GET /api/v1/jobs/{job_id}/output?stream=stdout&cursor=0&max_bytes=65536
```

响应：

```json
{
  "job_id": "uuid",
  "stream": "stdout",
  "chunk": "...",
  "next_cursor": 1234,
  "eof": false,
  "truncated": false,
  "total_bytes": 12345
}
```

- cursor 使用字节偏移，内部处理 UTF-8 边界。
- cursor 超过当前 EOF 返回空 chunk。
- 输出已清理返回 410。
- stdout/stderr 使用独立 cursor。
- WS 只发送“有新输出”的元数据，HTTP cursor 是可靠恢复真源。

---

## 6. 进程生命周期与取消

### 6.1 容器标签

所有托管容器必须带：

```text
verbot.managed=true
verbot.job_id=...
verbot.task_id=...
verbot.run_id=...
verbot.worker_id=...
```

### 6.2 启动对账

Python 启动时：

1. 查询 Java 中 active Job。
2. 扫描带 `verbot.managed=true` 的容器。
3. 对失联 Job 的容器执行 kill。
4. 将对应 Job 置为 `unknown`，等待恢复策略判定。
5. 绝不处理无 label 的容器。

### 6.3 取消语义

取消状态必须区分：

- `cancel_requested`：请求已受理。
- `cancelled`：已确认容器终止。
- `cancel_failed`：kill 未确认，保留真实错误。

`stop_task`、`stop_agent`、应用关闭的级联顺序：

```text
取消图协程 → 取消该 Run 全部 Job → 等待 kill 确认 → 收口 Task/Run
```

现有 Java stop 的 best-effort 语义保留为兼容路径，但新增 Job stop 必须返回确认结果。前端只有在服务端返回 `cancelled` 时才显示“已安全停止”。

### 6.4 租约与 fencing

| 项目 | 默认值 |
|---|---|
| Job 租约 | 30 秒 |
| Job 心跳 | 5 秒 |
| 失联判定 | 租约过期 |
| 完成/取消写入 | 必须匹配 fencing token |

同时修复 `EffectQueue.mark_dead`：增加 owner/generation 守卫，旧 worker 不得误标新 worker 的 effect。

---

## 7. 工具执行账本与重试

### 7.1 账本模型

新增：

- `tool_executions`：一次逻辑工具调用。
- `tool_execution_attempts`：每次实际执行。

稳定幂等键：

```text
sha256(task_id | run_id | step_order | tool_call_id | tool | canonical_args_hash)
```

Java 只保存参数 hash 和脱敏 preview；完整参数从 LangGraph checkpoint 恢复，避免把命令或密钥复制到业务表。

### 7.2 工具执行状态机

```text
pending → running → succeeded | failed
                  → unknown
failed → retry_wait → running
```

### 7.3 ToolSpec 策略字段

```text
retry_mode: never | transient | idempotent
max_attempts
base_delay_ms
max_delay_ms
side_effect: none | idempotent | unknown
supports_background
output_limit_bytes
```

默认策略：

| 工具类型 | 自动重试 | 结果缓存 |
|---|---|---|
| 只读工具：file_read、静态 web_scrape、搜索 | 瞬态错误最多 3 次 | 可以 |
| 原子写工具：file_write、导出 | 仅在哈希/原子写可验证时 | 不可以 |
| code_exec、shell_exec | 默认不重试 | 不可以 |
| delegate、MCP 写操作 | 默认不重试 | 不可以 |
| 权限、路径、参数、用户拒绝 | 不重试 | 不可以 |

### 7.4 错误分类

| 类别 | 示例 | 处理 |
|---|---|---|
| `RetryableTransient` | 429、503、连接失败、明确未执行的超时 | 按策略退避重试 |
| `NonRetryable` | 参数、权限、路径、用户拒绝 | 立即失败并回灌模型 |
| `OutcomeUnknown` | 请求可能已到达、副作用可能已发生 | 不自动重试，进入人工确认 |
| `SideEffectCommitted` | 已成功 | 记录结果，不重试 |

### 7.5 退避与取消

- full jitter。
- 默认 1 秒起步，30 秒封顶，最多 3 次 attempt。
- 遵守 `Retry-After`。
- 每次重试前检查 `CancelledError`、Mandate、stop、token budget、max turns。
- 重试 sleep 必须移出 `steer.critical_section`，避免阻塞插话。

---

## 8. 任务级恢复

### 8.1 前置修正

#### thread_id 隔离

当前主图 `thread_id` 直接使用 `session_id`，同一 Session 的多个任务会共享 checkpoint。

新规则：

```text
主任务 thread_id = task:{task_id}
worker thread_id = task:{task_id}:worker
```

保留 legacy 只读回退；新任务不再使用 session 级 thread_id。

#### 面包屑与步骤

- 正常终态清理 Redis 面包屑。
- 恢复前校验 Java 状态、checkpoint、面包屑、Mandate、thread_id。
- `task_steps` 增加 `run_id`，并增加 `(task_id, run_id, step_order)` 唯一键，避免重试覆盖历史步骤。

### 8.2 恢复记录

新增 `task_run_recoveries`：

- `recovery_id`
- `task_id`
- `source_run_id`
- `target_run_id`
- `reason`
- `policy`
- `state`
- `attempt_count`
- `last_error`
- 时间戳

### 8.3 自动恢复白名单

只有同时满足以下条件才自动恢复：

1. 任务为 `waiting_input`，仅重新挂起 plan/clarify，不继续执行副作用。
2. 或 executing 任务的最后一个 checkpoint 位于干净边界。
3. 所有工具执行都有明确终态，没有 `unknown` 或未完成非幂等写。
4. Mandate 有效，任务未被取消。
5. 每个失败类型最多自动恢复 1 次。

恢复必须创建新的 `task_runs` attempt，不能复活已被 watchdog 收口的旧 run。

### 8.4 Effect resume

只有 Java claim API、工具幂等账本、checkpoint 校验全部就绪后，才启用 Effect `resume`。

payload 只允许：

```text
task_id
source_run_id
target_run_id
resume_token
```

禁止写入 `agent_config`、API key、Token 或完整工具参数。

### 8.5 Watchdog 收敛统一

当前 `TaskRunWatchdog` 与 `TaskWatchdog` 存在时间窗：任务可能已 error，但 run 仍 active、槽仍被占用。

设计上统一为一个收敛入口：

```text
失联检测 → 恢复资格判定 → 新 run 或 needs_attention → 释放槽 → 写事件
```

禁止出现“任务已终态但槽永久占用”的中间态。

---

## 9. 缓存设计

### 9.1 Provider prompt cache

扩展 usage 契约和 `llm_usage`：

```text
run_id
cached_input_tokens nullable
cache_creation_input_tokens nullable
cache_report_status: reported | not_reported | unsupported
tool_cache_hits
```

要求：

- 解析 `usage_metadata.input_token_details.cached_tokens` 及供应商字段。
- 未知不能默认写成 0。
- `max_turns` 强制总结调用也必须上报 usage。
- `cache_hits` 保留兼容，但必须明确口径，不能与 cached tokens 混用。

### 9.2 工具结果缓存

只缓存只读、确定性工具。

缓存键：

```text
user + agent + workspace_revision + tool_name + tool_version
+ canonical_args_hash + permission_scope
```

| 工具 | TTL | 附加失效条件 |
|---|---|---|
| 文件读取 | 60 秒 | 文件 hash/mtime |
| 静态网页抓取 | 300 秒 | URL + 请求头 hash |
| 搜索 | 120 秒 | 查询 + 过滤条件 |

禁止缓存：file_write、发消息、delegate、shell、MCP 写操作。

命中写入 `tool_executions` 和指标，不重复执行 handler。

### 9.3 客户端实例缓存

保留 `_cached_model`。主 ReAct 路径改为复用客户端，或按 `(role, temperature, tool_schema_hash)` 缓存 bound model。

该缓存只减少连接和对象创建开销，不计入 prompt cache 命中。

---

## 10. 前端设计

### 10.1 新增 JobStore

新增：

- `frontend/src/api/job.ts`
- `frontend/src/stores/job.ts`
- `frontend/src/components/workbench/JobOutput.vue`
- 统一 polling composable

不要把 Job 状态继续塞进 TaskStore。

### 10.2 提交入口

Dashboard 和 Voice 两个提交入口都要适配 Job 身份。Task 提交时不一定立即创建 Job，因此：

- TaskDetail 增加 `active_jobs`。
- 工具开始后台执行时，WS/工具卡返回 `job_id`。
- 侧栏“后台任务”改为以 `job_id` 为 key，Agent 仅作为分组维度。

### 10.3 WS 事件

新增：

```text
job_status
job_output_available
task_status
```

`job_output_available` 只携带：

```json
{
  "job_id": "...",
  "stream": "stdout",
  "offset": 1234,
  "length": 512,
  "seq": 7,
  "final": false
}
```

前端收到后按 cursor 拉取。现有 Task 流序号跨 Run 会混用，不能直接作为 Job 输出序号。

### 10.4 交互状态

- 停止按钮：`idle → requesting → cancel_requested → cancelled/cancel_failed`。
- 只有服务端确认容器终止才显示“已安全停止”。
- 工具卡增加 stdout/stderr 页签、暂停滚动、下载、截断提示。
- TaskDrawer 展示 prompt cache tokens、tool cache hits、`not_reported` 状态。
- Output 列表 API 增加 `task_id/job_id` 服务端过滤。
- 替换 Dashboard 当前无单飞保护的 4 秒轮询，改为 WS 终态 + 带退避的兜底轮询。

---

## 11. 数据模型

### 11.1 `harness_jobs`

| 字段 | 说明 |
|---|---|
| `job_id` | 主键 |
| `idempotency_key` | 唯一，稳定幂等键 |
| `task_id` / `run_id` | 所属任务与 run |
| `agent_id` / `user_id` | 归属 |
| `tool` / `args_hash` | 工具名与参数 hash |
| `args_preview` | 脱敏、截断预览 |
| `state` | Job 状态 |
| `attempt_no` | 执行 attempt |
| `container_name` | 内部使用，不对外暴露 |
| `worker_id` | 当前 worker |
| `fencing_token` | 租约 fencing |
| `lease_expires_at` | 租约到期时间 |
| `exit_code` | 退出码 |
| `timed_out` / `cancelled` / `truncated` | 结果标志 |
| `stdout_bytes` / `stderr_bytes` | 输出长度 |
| `spool_ref` | 不透明 spool 引用 |
| `error_code` / `error_message` | 脱敏错误 |
| `created_at` / `started_at` / `finished_at` | 时间戳 |
| `output_retention_until` | 输出清理时间 |

索引：

- `(task_id, created_at)`
- `(state, lease_expires_at)`
- `(user_id, state)`
- `UNIQUE(idempotency_key)`

### 11.2 `tool_executions`

| 字段 | 说明 |
|---|---|
| `execution_id` | 主键 |
| `idempotency_key` | 唯一 |
| `task_id` / `run_id` | 所属 |
| `step_order` / `tool_call_id` | ReAct 调用坐标 |
| `tool` / `args_hash` | 工具与参数 |
| `retry_mode` / `max_attempts` | 重试策略快照 |
| `state` | 执行状态 |
| `attempt_count` | 已尝试次数 |
| `result_ref` | Job 或 tool_result_event 引用 |
| `error_class` / `error_code` / `error_message` | 错误分类 |
| `created_at` / `updated_at` / `finished_at` | 时间戳 |

### 11.3 `tool_execution_attempts`

| 字段 | 说明 |
|---|---|
| `attempt_id` | 主键 |
| `execution_id` | 所属逻辑执行 |
| `attempt_no` | 第几次 |
| `state` | 尝试状态 |
| `worker_id` / `fencing_token` | worker 租约 |
| `started_at` / `finished_at` | 时间 |
| `duration_ms` | 耗时 |
| `error_class` / `result_ref` | 结果 |

### 11.4 `task_run_recoveries`

记录自动恢复的来源、目标、原因、策略和结果。

### 11.5 现有表 additive 扩展

- `llm_usage`：增加 `run_id`、`cached_input_tokens`、`cache_creation_input_tokens`、`cache_report_status`、`tool_cache_hits`。
- `task_steps`：增加 `run_id`，增加 `(task_id, run_id, step_order)` 唯一键。
- `tasks`：增加 stop 确认字段 `stop_requested_at`、`stop_confirmed_at`、`stop_error`。

### 11.6 迁移约束

- 新增 `database/migrations/YYYY-MM-DD_<slug>.sql`。
- 同步 `database/schema.sql`。
- 只做 additive：加表、加列、加索引。
- 不删列、不改类型、不回填历史 canonical event。
- rollback 脚本只供人工演练，不参与自动迁移。

---

## 12. API 与事件契约

### 12.1 公共 API

```text
GET    /api/v1/jobs?task_id=&state=&cursor=&limit=
GET    /api/v1/jobs/{job_id}
GET    /api/v1/jobs/{job_id}/output
POST   /api/v1/jobs/{job_id}/cancel
POST   /api/v1/jobs/{job_id}/retry
```

归属校验：

- Job 必须属于当前用户。
- Task 不能已软删。
- 不存在、越权、软删统一 404，不枚举。
- `job_id` 格式非法 400。

### 12.2 Python 内部 API

```text
POST   /api/v1/internal/harness/jobs
POST   /api/v1/internal/harness/jobs/{job_id}/claim
PUT    /api/v1/internal/harness/jobs/{job_id}/heartbeat
PUT    /api/v1/internal/harness/jobs/{job_id}/result
POST   /api/v1/internal/harness/jobs/{job_id}/cancel
GET    /api/v1/internal/harness/jobs?state=
```

继续使用 `X-Internal-Key`。所有写操作必须携带 `fencing_token`。

### 12.3 Canonical events

新增事件类型：

```text
job_queued
job_started
job_succeeded
job_failed
job_cancel_requested
job_cancelled
job_unknown
tool_retry_scheduled
tool_execution_unknown
run_recovery_requested
run_recovered
```

约束：

- payload 只存引用、长度、哈希、枚举和错误码。
- stdout/stderr 正文不进入 event。
- `run_recovered` 仅在恢复成功后发射。
- 同步修改 `contracts/events/canonical-events.yaml`、Java `EventRegistry`、Python semantic event 白名单和测试。

### 12.4 WS events

新增：

```text
job_status
job_output_available
task_status
```

同步修改：

- `contracts/ws/events.md`
- `ai-python/app/schemas/ws_events.py`
- `frontend/src/ws/client.ts`
- 前端 dispatch 和恢复逻辑

---

## 13. 安全与一致性

### 13.1 安全边界

- 后台 Job 仍走同一工具门禁、审批、限流和 Mandate 检查。
- 轮询/取消作为 Agent 工具时使用独立限流，避免正常轮询耗尽每分钟 60 次工具额度。
- spool 路径不可由模型参数指定。
- 输出继续遮蔽宿主路径。
- 取消只接受 `job_id`，不接受任意容器名。
- 容器 label 由 runner 生成，模型不能伪造。
- 命令参数不写入 Java 明文列，只存 hash 和脱敏 preview。

### 13.2 一致性边界

- Java 业务写入与 callback dedup 同事务。
- Job claim 使用行锁 + fencing token。
- Python 失联后，旧 worker 的结果写入必须被拒绝。
- Task stop 只有在 Job 取消确认或明确 `cancel_failed` 后才收口。
- `unknown` 结果不得自动重跑非幂等工具。
- 共享 spool/checkpointer 不可用时，跨 worker 自动恢复 fail-closed。

---

## 14. 分阶段实施

### Phase 0：契约与安全地基

1. 修 `thread_id` 隔离。
2. 正常终态清理面包屑。
3. `EffectQueue.mark_dead` 增加 fencing。
4. `task_steps` 增加 run 维度。
5. stop 增加确认语义。
6. usage 增加 run_id/cache 字段。
7. 修 `ToolResult(ok=False)` 结构化错误丢失。
8. Output API 增加 task/job 过滤。
9. 修前后端 retry 条件和 OpenAPI 漂移。
10. 增加契约测试，锁定 Python schema、OpenAPI、前端类型。

### Phase 1：Job + 有界输出

1. 新增 `harness_jobs` 表和 Java 控制 API。
2. 新增 Python Job Manager 和异步 Runner。
3. 接入共享 spool、配额、游标读取。
4. `code_exec/shell_exec` 增加 background。
5. JobStore、WS 提示、增量输出组件、取消级联。
6. 启动 reconciler 和孤儿容器清理。

### Phase 2：工具账本与重试

1. 新增 `tool_executions/tool_execution_attempts`。
2. ToolSpec retry policy。
3. 只读工具瞬态重试。
4. 工具结果缓存。
5. 重试事件和指标。

### Phase 3：安全恢复

1. 新增 `task_run_recoveries`。
2. 恢复资格判定。
3. 先只恢复 waiting_input 和干净边界任务。
4. 启用 Effect resume。
5. Chaos 验证无重复副作用。

### Phase 4：缓存优化

1. Provider prompt cache 采集与展示。
2. 工具结果缓存命中率优化。
3. bound model 客户端复用。
4. 缓存成本/命中看板。

---

## 15. 测试与验收

### 15.1 单元测试

- Job 状态机。
- 工具执行状态机。
- 幂等键生成。
- UTF-8 cursor 边界。
- 输出配额与截断。
- 重试分类和退避。
- fencing token 拒绝旧 worker。
- 缓存键与失效。

### 15.2 集成测试

- 真实 Docker 长输出：内存有界、磁盘不超配额。
- 后台提交不阻塞事件循环。
- 取消、超时、kill 失败。
- 服务重启后的孤儿容器对账。
- 多 Job 并发与队列上限。
- spool 不可用时 fail-closed。
- 跨用户读取/取消拒绝。
- Task stop 级联取消全部 Job。

### 15.3 Java 测试

- Job claim 租约和 fencing。
- 并发 claim 单赢家。
- 回调幂等。
- 恢复 CAS 和新 run 创建。
- Task/Run/槽收敛一致性。
- 迁移应用与回滚演练。

### 15.4 前端测试

- JobStore 单飞轮询、退避、页面隐藏暂停、终态停止。
- `job_output_available` 幂等、乱序、缺口、cursor 补拉。
- 取消状态机。
- 重试返回新 Job 身份。
- 缓存字段缺失展示 `not_reported`。
- 真实浏览器 E2E：提交 → 后台输出 → 断线补拉 → 取消 → 重试 → 恢复 → 缓存展示。

### 15.5 验收指标

1. 命令输出 100MB 时，Python RSS 不随输出线性增长，单 Job 落盘不超过配额。
2. 后台提交 p95 < 500ms。
3. 执行期间 WS 心跳和插话正常。
4. 取消 p95 < 5 秒；kill 未确认时绝不显示“已停止”。
5. 服务重启后 60 秒内清完托管孤儿容器。
6. 100% 工具调用具备稳定幂等键和 attempt 账本。
7. 非幂等工具在 chaos 测试中零重复副作用。
8. 自动恢复只发生在白名单安全状态，每个失败最多 1 次。
9. 缓存字段缺失显示 `not_reported`，不被写成 0。
10. OpenAPI、Python schema、前端类型契约测试通过。

---

## 16. 上线与回滚

### 16.1 开关

```text
harness.jobs.enabled=false
harness.output.max-bytes-per-stream=10485760
harness.output.max-bytes-per-job=20971520
harness.output.retention-hours=24
harness.jobs.max-concurrent=8
harness.jobs.max-concurrent-per-user=2
harness.jobs.max-concurrent-per-run=2
harness.jobs.max-queued-per-user=20
harness.jobs.default-timeout-seconds=900
harness.jobs.max-timeout-seconds=3600
harness.retry.max-attempts=3
harness.recovery.enabled=false
harness.cache.tool-results.enabled=false
```

### 16.2 上线顺序

1. 应用 additive migration。
2. 部署 Java 控制 API，保持开关关闭。
3. 部署 Python Runner/Job Manager，保持开关关闭。
4. 部署前端 Job UI，保持隐藏。
5. 灰度开启 `harness.jobs.enabled`。
6. 观察错误率、RSS、磁盘、取消确认率、孤儿容器数。
7. 再开启工具重试、恢复和缓存。

### 16.3 回滚

- 关闭 `harness.jobs.enabled`，新请求回退同步路径。
- 运行中 Job 继续由旧 worker 收口，不强制删除。
- 回滚代码不删除新表/新列。
- spool 保留至保留期结束。
- 自动恢复开关独立关闭，不影响 Job 执行。

---

## 17. 风险与缓解

| 风险 | 缓解 |
|---|---|
| 共享 spool 成为单点 | 使用共享卷或对象存储适配层；不可用时 fail-closed |
| SQLite checkpointer 不支持多 worker | 单 Run 单写者租约；跨 worker 恢复要求共享 checkpointer |
| Docker CLI 子进程随 Python 崩溃遗留 | 容器 label + 启动 reconciler |
| 输出反压导致容器卡住 | 有界队列 + 超时 + 配额后继续 drain |
| 旧 worker 迟到写入 | fencing token + 条件更新 |
| 非幂等工具重复执行 | 默认不重试，未知结果进入人工确认 |
| Task stop 假成功 | 取消确认状态机，区分 requested/cancelled/failed |
| 事件表膨胀 | canonical event 只存元数据，正文走 spool/账本 |
| 缓存越权 | 缓存键包含 user/agent/workspace/permission scope |
| 前后端契约漂移 | OpenAPI/Python schema/前端类型三方契约测试 |

---

## 18. 明确不做的理由

| 不做项 | 理由 | 重新评估条件 |
|---|---|---|
| Kubernetes / Argo | 当前规模不需要额外编排层，运维成本高于收益 | 多机自动扩缩容、GPU 调度或复杂部署成为瓶颈 |
| 独立消息队列 | 已有 MySQL、Redis、Effect；新增 MQ 会带来投递与 DB 一致性复杂度 | DB claim 成为吞吐热点或需要跨服务 fan-out |
| Effect Queue 作为通用 Job 执行器 | Effect 面向 callback/notify，缺少 Job 并发、输出、取消和副作用幂等 | 生命周期模型被证明完全一致并愿意重写调度器 |
| stdout/stderr 进入 canonical events | event 有 16KB/256KB 限制，且设计目标是引用而非日志正文 | 不改变；正文始终走 spool + cursor API |
| 缓存副作用工具 | 命中即跳过真实执行，可能重复或错误产生业务动作 | 具备严格幂等键、原子提交和结果验证 |
| 自动重试 shell/delegate/MCP 写操作 | 超时不代表未执行，自动重试会放大重复副作用 | 工具显式声明 retry_safe 或提供幂等 token |
| 无共享 spool/checkpointer 时跨 worker 恢复 | worker 本地状态不可见，强行恢复会丢输出、丢上下文或错误重跑 | spool 与 checkpointer 共享，并有租约和 fencing |

---

## 19. 最终决策

1. 新增独立 Job 控制面，不扩建 Effect Queue。
2. Java MySQL 是 Job、工具执行、恢复的唯一业务真源。
3. Python 是执行面，Docker 是运行时，共享 spool 是输出数据面。
4. 同步工具默认行为不变；长命令显式进入后台 Job。
5. 输出必须执行期有界，不能只做返回前截断。
6. 工具重试必须以幂等账本为前提。
7. 自动恢复只覆盖可证明安全的状态。
8. 缓存只覆盖只读、确定性工具；provider prompt cache 单独计量。
9. WS 是提示通道，HTTP cursor 是输出恢复真源。
10. 无法证明状态完整时，宁可诚实失败，也不虚假恢复。

---

## 20. 并发与锁序约定（强制）

M1 引入用户级串行化后，Harness 写路径的加锁顺序必须全局一致，否则会成环死锁：

| 路径 | 加锁顺序 | 说明 |
|---|---|---|
| `create`（M1） | `tasks` → `users` → `harness_jobs` | 归属用 `selectTaskScopeForUpdate`（**当前读**）先锁任务行；再 `lockUserRow`；幂等查询、queued 配额、插入、事件全在锁内 |
| `retry` | `users` → `harness_jobs`（原 Job） | `lockActiveUser` 过滤软删用户；随后 `selectForUpdate(originalJobId)` |
| `claim` / `userCancel` / `cancelByRun` / 租约清扫 | `harness_jobs` | 单 Job 行锁，不涉及 users |

1. **禁止**任何新代码采用 `users → tasks` 顺序（即持有用户行锁后再申请任务行锁）。当前全仓无此路径，新增即引入死锁风险。
2. 归属解析必须用**当前读**（`FOR UPDATE`）：MySQL 默认 REPEATABLE READ 下，事务第一次普通 SELECT 会建立快照；若快照早于用户行锁，锁内的 `countQueuedByUser` 与幂等重读仍会漏掉并发已提交的 Job，M1 的 TOCTOU 会原样存在（`TaskRunService#ensureTeamParentRun` 是同类先例）。
3. `create` 用 `lockUserRow`（**不过滤** `is_deleted`），保持「404 只由 tasks 归属决定」；`retry` 用 `lockActiveUser`（过滤软删），因为它是用户主动操作。
4. 锁内只允许短 SQL：入参校验、`spool.isReady()` 等非事务 IO 必须在锁外。

## 21. timeout 钳制口径与部署约束

1. **权威口径**：Java claim/create 返回的 `timeout_seconds` 是 effective timeout；Python 重放时以它为权威，不得用原 `request.json` 的 `timeout_s` 做精确相等比较。
2. Python 现行判定（`_timeouts_reconcilable`）：文档值必须等于其自身经 `_effective_timeout_seconds` 的结果，且 `claim ≤ document`；差异只能来自「Java 上限更小」这一种配置分叉，其余一律 `JOB_RETRY_MISMATCH` 并 fail-closed。
3. **部署约束**：`verbot.harness.jobs.max-timeout-seconds`（Java，默认 3600）应 **≤** `harness_background_max_timeout_seconds`（Python，默认 3600）。若 Java 上限更大（如 7200），Java 账本会记录超过 Python 沙箱硬上限的值，Python 会在 3600s 提前 `timed_out`——不产生错误终态，但账本时长与实测不一致，排障会困惑。
