# H3A-C · Harness Job 契约冻结 报告

- 依据：`doc/电子规划/ag/cards/H3A-C-CONTRACTS.md`、`doc/电子规划/ag/design/R-Batch3A-规划.md` §3
- 性质：**additive**；只改契约真源，不改任何代码/数据库/规划文档
- 状态：3 个契约文件已更新并自检通过；**未 commit / 未 push**，未重启服务
- 基线：工作区已有其他并行泳道（H3A-J / H3A-P1 / B25-03）的未提交改动，本卡未触碰

## 1. 改动清单

| 文件 | 行数（histogram diff） | 内容 |
|---|---|---|
| `contracts/events/canonical-events.yaml` | +70 / -0 | 新增 9 个 `job_*` canonical 事件 |
| `contracts/ws/events.md` | +103 / -0 | 事件总表 #14-16；新增 §5.12/§5.13/§5.14 |
| `contracts/openapi/java-api.yaml` | +1197 / -0 | 新增 `job` tag、10 个路径、16 个 schema |

均为纯追加，无既有行改动（见 §5 自检 4）。

## 2. Canonical events（producer=java，status=implemented，sensitivity=public）

| event | critical | semantic_key | payload_required |
|---|---|---|---|
| `job_queued` | false | `job:{job_id}:queued` | `[job_id, state]` |
| `job_started` | false | `job:{job_id}:started` | `[job_id, state]` |
| `job_succeeded` | true | `job:{job_id}:succeeded` | `[job_id, state]` |
| `job_failed` | true | `job:{job_id}:failed` | `[job_id, state]` |
| `job_timed_out` | true | `job:{job_id}:timed_out` | `[job_id, state]` |
| `job_cancel_requested` | false | `job:{job_id}:cancel_requested` | `[job_id, state]` |
| `job_cancelled` | true | `job:{job_id}:cancelled` | `[job_id, state]` |
| `job_cancel_failed` | true | `job:{job_id}:cancel_failed` | `[job_id, state]` |
| `job_unknown` | false | `null`（可重复发生） | `[job_id, state]` |

字段写法与既有条目一致（`name/producer/critical/status/semantic_key/payload_required/sensitivity`）；
每个事件名 ≤32 字符。payload 仅允许 `job_id, state, tool, exit_code?, error_code?`（正文不入事件）。

## 3. WS（producer=python）

- §4 事件总表新增 #14 `job_status`、#15 `job_output_available`、#16 `task_status`（预留）。
- §5.12 `job_status`：`{job_id, task_id, state, exit_code?, error_code?, stdout_bytes, stderr_bytes}`；
  state 与 `harness_jobs.state` 同 9 词表；`exit_code/error_code` 可空。
- §5.13 `job_output_available`：`{job_id, stream, offset, length, seq, final}`；明确只是提示，
  HTTP 输出游标是恢复真源；同一 `job_id+stream` 的 `seq` 仅进程内单调，重启可重置。
- §5.14 `task_status`：仅登记事件名，**3A 不发、3B 接线**，字段留待 3B 冻结。
- 三个事件均未携带输出正文、命令原文、宿主/spool 路径、容器名、worker/fencing/租约字段；
  WS 仍由 Python 唯一发出（D3 不变）。

## 4. OpenAPI（新增 tag `job`）

公共（JWT，继承全局 `bearerAuth`）：

| 方法 | 路径 | operationId |
|---|---|---|
| GET | `/api/v1/jobs` | `listJobs` |
| GET | `/api/v1/jobs/{job_id}` | `getJob` |
| GET | `/api/v1/jobs/{job_id}/output` | `getJobOutput` |
| POST | `/api/v1/jobs/{job_id}/cancel` | `cancelJob` |

内部（`X-Internal-Key`）：

| 方法 | 路径 | operationId |
|---|---|---|
| POST | `/api/v1/internal/harness/jobs` | `internalCreateHarnessJob` |
| GET | `/api/v1/internal/harness/jobs` | `internalListHarnessJobs` |
| POST | `/api/v1/internal/harness/jobs/{job_id}/claim` | `internalClaimHarnessJob` |
| PUT | `/api/v1/internal/harness/jobs/{job_id}/heartbeat` | `internalHeartbeatHarnessJob` |
| PUT | `/api/v1/internal/harness/jobs/{job_id}/result` | `internalReportHarnessJobResult` |
| POST | `/api/v1/internal/harness/jobs/{job_id}/cancel` | `internalConfirmHarnessJobCancel` |

新增 schema（16）：`JobState`、`JobPublic`、`JobListData`、`JobOutputData`、`JobCancelData`、
`InternalJobCreateRequest`、`InternalJobCreateData`、`InternalJob`、`InternalJobListData`、
`InternalJobClaimRequest`、`InternalJobClaimData`、`InternalJobHeartbeatRequest`、
`InternalJobHeartbeatData`、`InternalJobResultRequest`、`InternalJobResultData`、
`InternalJobCancelRequest`。

口径摘要：

- `InternalJob` 覆盖 `harness_jobs` 全部 30 列（含 idempotency_key/args_hash/worker_id/fencing_token/
  container_name/lease_expires_at/spool_ref）；公共 `JobPublic` 覆盖其余可公开列，
  **不出现** `worker_id/fencing_token/container_name/spool_ref/lease_expires_at`。
- `JobOutputData`：`job_id, stream, chunk, next_cursor, eof, truncated, total_bytes`；
  `max_bytes` 1..65536（默认 65536），cursor 为字节偏移，UTF-8 边界回退，eof 仅终态且读完，
  过期 410（`OUTPUT_EXPIRED`），其它 404。
- 取消：`queued→cancelled`、`running→cancel_requested`、`unknown→409 JOB_UNKNOWN`；
  响应 `{job_id, state, confirmed}`，仅 `cancelled` 时 `confirmed=true`。
- 错误复用 `ApiResponse`（code/message/data），不新增数字业务码；描述中使用符号标识
  `JOB_UNKNOWN / OUTPUT_EXPIRED / FENCING_STALE / JOB_NOT_CLAIMABLE / JOB_NOT_RUNNING /
  JOB_STATE_CONFLICT / JOB_LIMIT_EXCEEDED`。
- 创建按 `idempotency_key` 幂等，重复返回已有 Job；归属由 Java 从 `tasks` 行解析；
  `timeout_seconds` 默认 900、上限 3600。
- claim 单赢家、每次 claim 新 `fencing_token`；heartbeat/result/internal cancel 必须携带
  worker_id + fencing_token，旧 token 409。

## 5. 自检输出

### 5.1 Python YAML 解析

```text
OK contracts/events/canonical-events.yaml dict
OK contracts/openapi/java-api.yaml dict
```

`contracts/ws/events.md` 是 Markdown（首行 `>` 引用块），`yaml.safe_load` 本来就会报
`ScannerError`（改动前同样如此，非本次引入）；已改用结构断言校验：§5.12/§5.13/§5.14 标题存在、
事件总表 #14-16 存在、事件名无重复、两段 JSON 的 `type` 与字段表逐项匹配。

### 5.2 重复检查

```text
canonical events: 50 条，重复: []
事件总表事件名重复: []
新增路径原始行出现次数: 9 个路径各 1 次
新增 schema 名原始出现次数: 16 个各 1 次
YAML 重复键扫描: 仅既有 '/api/v1/reports'（改动前已存在，本卡未触碰）
```

### 5.3 OpenAPI 结构与边界

```text
paths: 119, schemas: 190
missing paths: []
unresolved $ref: []
job tag declared: True
public JobPublic forbidden fields: []
InternalJob missing columns: []
public ops: 继承全局 bearerAuth；internal ops: 全部 security=[{internalKey: []}]
```

### 5.4 git diff

```text
$ git diff --histogram --stat -- contracts/
 contracts/events/canonical-events.yaml |   70 ++
 contracts/openapi/java-api.yaml        | 1197 ++++++++++++++++++++++++++++++++
 contracts/ws/events.md                 |  103 +++
 3 files changed, 1370 insertions(+)
```

说明：`contracts/openapi/java-api.yaml` 的默认 Myers diff 因 YAML 中重复的
`type: object/properties/description` 片段产生病态对齐，显示 5891 行改动/2347 删除；
`--histogram` / `--patience` / `--minimal` 均显示 **1197 行纯新增、0 删除**，
Python difflib 对比 HEAD 也仅 3 处插入。文件内容确认纯 additive。

`git diff --stat` 全树还包含其他并行泳道的改动（`ai-python/tests/*`、`database/schema.sql`、
`ai-python/app/safety/permission_policy.py` 等），**非本卡产生、本卡未触碰**。
本卡范围内 `git status --porcelain contracts/` 仅 3 个 M。

## 6. 未决点

1. **EventRegistry 对拍暂红（预期中间态）**：YAML 现 50 条，Java `EventRegistry` 仍 41 条。
   H3A-J 必须原样登记 9 个 `job_*`（critical 如上表、status=implemented、semantic_key、
   payload_required），并更新 `EventRegistryContractTest.nonCriticalSetIsExplicit` 的白名单
   （新增 job_queued/job_started/job_cancel_requested/job_unknown）。落地前该测试必红。
2. **错误码口径**：本卡只使用符号错误标识，未新增文档 1.5 的数字业务码；H3A-J 若需要
   `409xx/410xx` 数字码，应在实现前补进本文档与 ApiResponse 说明（当前描述已给出语义）。
3. **分页默认值**：规划只给 `limit/cursor` 未给默认值；本卡取列表默认 20、上限 100
   （内部列表同），如 Java 实现另有约定需回改本契约。
4. **`task_status` 字段**：按卡面仅预留事件名，payload 待 3B 冻结；3A 实现不得发送。
5. **既有问题（不在本卡范围）**：`contracts/openapi/java-api.yaml` 中 `/api/v1/reports`
   路径已存在两处定义（YAML 解析保留后者）。本卡只追加、未修复，建议单独开卡收敛。
6. **WS 类型口径**：`job_status.stdout_bytes/stderr_bytes` 与 `job_output_available.seq/offset`
   定为 Long（int64），`length` 为 Integer；H3A-P2 的 Pydantic 模型须一致。
7. 本卡未创建/修改任何 Java/Python/DB 代码；未 commit、未 push、未改 `.env`、未重启服务。