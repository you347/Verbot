# H3A-C 契约冻结（Harness Job）

## 目标

把 `R-Batch3A-规划.md` §3 的表/API/事件/WS 写入契约真源，供 Java/Python 并行实现；本卡只改契约文档，不改代码。

## 允许修改

- `contracts/events/canonical-events.yaml`
- `contracts/ws/events.md`
- `contracts/openapi/java-api.yaml`

## 禁止修改

- 任何 `backend-java/**`、`ai-python/**`、`frontend/**`、`database/**`。
- 不改已有事件/路径/字段的语义；只做 additive。

## 契约要求

### 1. canonical events

新增（producer=java，status=implemented，sensitivity=public，payload_required `[job_id, state]`）：

| event | critical | semantic_key |
|---|---|---|
| `job_queued` | false | `job:{job_id}:queued` |
| `job_started` | false | `job:{job_id}:started` |
| `job_succeeded` | true | `job:{job_id}:succeeded` |
| `job_failed` | true | `job:{job_id}:failed` |
| `job_timed_out` | true | `job:{job_id}:timed_out` |
| `job_cancel_requested` | false | `job:{job_id}:cancel_requested` |
| `job_cancelled` | true | `job:{job_id}:cancelled` |
| `job_cancel_failed` | true | `job:{job_id}:cancel_failed` |
| `job_unknown` | false | null |

payload 只允许短字段：`job_id, state, tool, exit_code?, error_code?`；禁止 stdout/stderr 正文、命令原文、宿主路径。

### 2. WS

在事件总表与逐条定义中新增：

- `job_status`：`{job_id, task_id, state, exit_code?, error_code?, stdout_bytes, stderr_bytes}`
- `job_output_available`：`{job_id, stream, offset, length, seq, final}`
- `task_status`：标注"契约预留，3A 不发；3B 接线"

约束：WS 仅 Python 发出；`job_output_available` 只是提示，HTTP cursor 是恢复真源；同一 job/stream 的 `seq` 单调（进程内）。

### 3. OpenAPI

新增 tag `job`，并新增：

公共（JWT）：

```text
GET  /api/v1/jobs
GET  /api/v1/jobs/{job_id}
GET  /api/v1/jobs/{job_id}/output
POST /api/v1/jobs/{job_id}/cancel
```

内部（internalKey）：

```text
POST /api/v1/internal/harness/jobs
GET  /api/v1/internal/harness/jobs
POST /api/v1/internal/harness/jobs/{job_id}/claim
PUT  /api/v1/internal/harness/jobs/{job_id}/heartbeat
PUT  /api/v1/internal/harness/jobs/{job_id}/result
POST /api/v1/internal/harness/jobs/{job_id}/cancel
```

Schema 必须覆盖 `R-Batch3A-规划.md` §3.1/§3.2 的全部字段；公共 DTO 不得出现 `worker_id/fencing_token/container_name/spool_ref/lease_expires_at` 等内部字段（内部 DTO 才允许）。
`output` 响应字段：`job_id, stream, chunk, next_cursor, eof, truncated, total_bytes`；`max_bytes` 1..65536。
错误约定复用现有 `ApiResponse`；404 用于不存在/越权/软删；输出过期 410。

## 自检

1. YAML 可解析：`py -3.14 -c "import yaml,pathlib;yaml.safe_load(pathlib.Path('contracts/events/canonical-events.yaml').read_text(encoding='utf-8'))"`。
2. OpenAPI 可解析（PyYAML 即可）。
3. 事件名与规划逐条一致，无重复。
4. `git diff --stat` 只含上述 3 个契约文件。

## 报告

`doc/电子规划/ag/report/H3A-C-报告.md`：新增事件/路径/schema 清单、自检输出、未决点。