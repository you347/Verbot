# P5 V2-P 验收记录（2026-11-12）

> 范围：V2-P Python `run_id` 贯通与 30s 心跳（V2 后半）。分支 `feat/runtime-v2-runs-python`，提交 `1115f34`，合并 `00a83fb`（用户批准）。**未 push**。

## 1. 交付

| 文件 | 改动 |
|---|---|
| `app/schemas/internal.py` | `TaskExecuteRequest` 增可选 `run_id` |
| `app/schemas/callback.py` | `CallbackTaskStatusRequest` 增可选 `run_id`（仅此一处） |
| `app/services/java_callback.py` | `report_task_status` 增 `run_id`；新增 `report_run_heartbeat`；`_request`/1-3-9 退避/死信未改 |
| `app/core/orchestrator.py` | `TaskRunContext.run_id`、`TaskGraphState.run_id`、`submit_task` 空 run_id→400、状态回调全带 run_id、30s 心跳协程（waiting_input 保留 / resume/stop/error 取消）、`_running_tasks` 降级为缓存注释 |
| `tests/test_run_lifecycle.py` | 新增 7 用例（缺 run_id 400、ctx/state、回调 JSON、心跳端点、心跳循环、waiting_input 保留） |
| `tests/test_session_contract.py` | 表数基线 25→29，补 4 张 P5 表存在性断言 |

**窄扩白名单（主控批准）**：`app/schemas/callback.py` 与 `app/services/java_callback.py` 仅因 T0-2a 心跳端点与 run_id 贯通所需；未改重试策略。

## 2. 验收原始输出

```text
tests/test_run_lifecycle.py + tests/test_session_contract.py: 20 passed
pytest tests/test_run_lifecycle.py -q: 7 passed
pytest tests/test_p1_acceptance.py -q: 19 passed, 2 skipped
相关回归（orchestrator/java_callback/multiagent/session/supervisor）: 108 passed

真实 Java 心跳联调（8082）：
临时 run heartbeat_at 10 分钟前 → Python report_run_heartbeat → {'code': 200}
SQL：heartbeat_at 更新到当前时间、host=v2p-test-host
清理：remaining = 0
```

## 3. 已知边界/偏差

1. **supervisor 父/子任务无 `task_runs`**：`TaskServiceImpl.supervise` 只建 tasks 行，`SupervisorTaskPayload` 无 run_id；Python 子任务回调传 `run_id=None`。用户裁决：**留给 V6/V7**（V7 加 supervisor 端到端用例）。
2. **`_restore_ctx_breadcrumb` 未持久化 run_id**：Python 重启后 resume 的 ctx 无 run_id、不启心跳；V7 kill -9 后走 retry 创建新 run，走 resume 则旧 run 已 restarted。V7 需确认口径。
3. **waiting_input 心跳持续**：plan 挂起期间心跳保留，避免 Java 90s 误判；但旧 TaskWatchdog 15 分钟后可能把任务置 error（V6 注意力/阶段问题）。
4. `test_session_contract` 的 25 表断言属 T0-B 基线更新漏项，本次同步为 29。
