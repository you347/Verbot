# G-B2 集成与真后端 E2E 报告（Wave B2 + Stage A）

- 日期：2026-11-23
- 集成分支：`feat/g-b2-integration`（从 master `36436c4` 创建）
- 合并后 master：fast-forward（不 push）
- 参与 Lane：WB-3c（已在 master）、WB-3d、WB-5、WB-6、WB-7A（Stage A）
- 纪律：未 push；未删除任何用户数据；密钥/Token 未出现在报告或证据 JSON。

## 0. 结论

| 项 | 结果 |
|---|---|
| WB-3c 事件查询 | 已在 master（`a6d78ef` + 报告 `36436c4`）；本轮未重复合并 |
| WB-3d Python 语义事件 | 已合入；真实任务产生 `tool_call_started/task_step_finished/tool_result_recorded/completion_decided/message_assistant_committed` 等事件 |
| WB-5 Trace UI | 已合入；真实浏览器显示 `事件 Trace 13 条`、session 事件 29 条；截图见 §6 |
| WB-6 决策包 | 已合入（纯文档）；D1-D8/D10 仍待签字 |
| WB-7A 自动拆解 + 依赖下发 | 已合入；真实单 Agent 调 3/3 成功，`depends_on` 已随确认下发 |
| 全量门禁 | Python `1513 passed / 14 skipped`；Java `514 run / 0 fail / 0 error / 74 skipped`；前端 `469 passed / 27 files`；type-check/type-check:tests 通过 |
| 真后端 E2E | **通过**：task `10714171340` decompose 200、2 子任务、children `10714171341/2`、parent `done`、session 事件 29 |

## 1. 提交与合并

- 主检出文档/G-A3 残留：
  - `28ad614 docs(ag): Wave B2/Qoder 触发卡与 G-A3 报告`
  - `555402f fix(ag): 收编 G-A3 快照根与 AG flags 测试隔离残留`
- Lane 分支：
  - `d0ff164 feat(ag): WB-3d Python 语义事件上报`
  - `3f9b6e4 feat(ag): WB-5 工作台事件 Trace UI v1`
  - `8e0b2c5 docs(ag): WB-6 AgentRun 与子智能体决策包`
  - `44b3a7f feat(ag): WB-7A 自动拆解与依赖下发`
- 合并提交（integration）：
  - `7bb64fd merge: WB-3d Python 语义事件`
  - `4472460 merge: WB-5 工作台事件 Trace UI`
  - `5bb6196 merge: WB-6 AgentRun 决策包`
  - `c42c2ea merge: WB-7A 自动拆解与依赖下发`
  - `fa84fcf fix(ag): WB-7A 单 Agent 自动拆解必须生成至少 2 子任务`
- 4 个 Lane 合并均无冲突（ort strategy）；WB-3c 已在 master，未重复合并。

## 2. 环境修复（不是代码绕过）

真后端启动时发现三处环境问题，已按最小范围修复：

1. **MySQL/Redis 容器未运行**：`docker ps` 为空，Java 启动连库失败。用 `scripts/dev.ps1 start` 只拉起依赖并应用迁移，未动前端/业务代码。
2. **`agent_event_log` 迁移半应用**：`schema_migrations` 记录 `skipped_object_errors=2`，但 `task_events` 仍是旧 7 列、`task_event_streams` 不存在，导致建任务 500。
   - 备份：`.run/g-b2/db-backup.sql`（`task_events` + `schema_migrations`，仅本地草稿，未入库）。
   - 重新执行 `database/migrations/2026-11-22_agent_event_log.sql`，补出 9 列 + `task_event_streams` + 唯一键；验证通过。
3. **Python 继承坏 `NO_PROXY`**：首次重启后所有 Java 回调报 `httpx.InvalidURL: Invalid port ':1]'`，worker 实际执行成功但状态无法回写，被 watchdog 收尾为 error。
   - 以干净 `NO_PROXY=127.0.0.1,localhost`（其余 proxy 清空）重启 Python；回调恢复。
   - 该问题也影响临时 E2E 客户端，客户端使用 `trust_env=False`。

重启范围：仅 Java(8082) / Python(8000)；Vite(5175) 单独启动；MySQL/Redis 保留。未运行 `stack.ps1 stop/start` 全栈重启。

## 3. 全量测试原始结果

```text
$ py -3.14 -m pytest -q
1513 passed, 14 skipped, 21 warnings in 73.29s (0:01:13)

$ JAVA_HOME='D:\JDK21' MYSQL_PORT=1 mvn -o test
Tests run: 514, Failures: 0, Errors: 0, Skipped: 74
BUILD SUCCESS

$ D:/Nodejs/npm.cmd run type-check
（无错误）
$ D:/Nodejs/npm.cmd run type-check:tests
（无错误）
$ D:/Nodejs/npm.cmd run test:run
Test Files  27 passed (27)
Tests       469 passed (469)
```

自动拆解 prompt 修复后：
```text
$ py -3.14 -m pytest tests/test_wb7a_decompose.py -q
32 passed, 13 warnings in 1.37s
```

## 4. 真后端 E2E（原始输出）

```text
LOGIN_FALLBACK=OK AGENTS=1
E2E_USER=1 AGENT_ID=1 AGENTS=1
TASK_ID=10714171340 SESSION_USED=True
DECOMPOSE_HTTP=200 CODE=200 SUBTASKS=2
SUPERVISE_HTTP=200 CODE=200 CHILDREN=[10714171341, 10714171342]
PARENT_STATUS=done SESSION=True
EVENTS_PARENT=4 CHILDREN={'10714171341': 12, '10714171342': 13} SESSION=29 SESSION_HTTP=200 TYPES={'created': 3, 'dispatched': 3, 'run_ended': 1, 'reported': 5, 'run_started': 2, 'cost_summarized': 4, 'tool_call_started': 2, 'task_step_finished': 2, 'completion_decided': 2, 'message_assistant_committed': 2, 'notification_sent': 2, 'tool_result_recorded': 1}
EVIDENCE=C:\Users\Lenovo\Desktop\Verbot\.run\g-b2\e2e-evidence.json
E2E_OK=1
```

- 证据 JSON：`.run/g-b2/e2e-evidence.json`（本地草稿，未入库；无 token/密钥）。
- 任务为真实 LLM（qwen-plus）+ 真实 Java/Python/MySQL/Redis；子任务执行了 `file_read`/`file_search`。
- 自动拆解修复前曾 422（单 Agent 时模型偶发只给 1 个子任务）；修复 prompt 后连续 3 次调用均 `200 / 2 subtasks`。
- 首次 E2E 因坏 NO_PROXY 导致回调失败，已由干净环境重启后消除；不是代码伪造。

## 5. WB-5 真前端证据

- Vite `http://127.0.0.1:5175` 单独启动。
- 真实浏览器登录 demo，打开会话 `341e758a-1d1f-4bb2-9ee6-8f005b8c485f`，选择子任务 `10714171341`。
- TaskTracker 显示：`事件 Trace 13 条`，事件卡包含任务创建/下发/运行开始/状态上报/助手消息落库/通知发送/运行结束等；数据来自 `/tasks/{id}/events`，非 fixture。
- 截图（本地草稿，未入库）：
  - `.run/g-b2/wb5-trace.png`（Trace 13 条）
  - `.run/g-b2/wb5-trace-events.png`（事件卡列表）
- 边界：事件 Trace 在右栏 TaskTracker + worker 内嵌；中栏 ThinkingChain 仍走 WS/TaskStep 回退，尚未把事件卡放进中栏（需扩 `ConversationPanel.vue` 白名单）。

## 6. 已知缺口 / 风险（不得当已通过）

1. **worker 事件缺 `run_id`（已修复）**：`88ffd62` 给 worker state 补 `subtask.run_id`，回归测试通过。补充 E2E task `10714171343` / children `10714171344,10714171345`：`tool_call_started`、`completion_decided` 的 `run_id` 均非 NULL（SQL 计数 `null_runid_tool_or_completion=0`）。**仍残留**：Java 的 `task_step_finished` 事件 `run_id` 为 NULL（Java 业务回调路径，非 Python worker state），WB-7/WB-8 统一回调时处理。
2. **WB-6 决策未签字**：D1-D8/D10 共 9 条阻塞，12 未决项；Stage B（delegate/AgentRun/worktree/权限交集）未启动。
3. **WB-3d 关键事件 fail-closed 未启用**：仍按 W-D7 best-effort；事件端点故障不会阻断任务，但也可能丢关键审计。
4. **clarify `message_id` 为空串**、用量上报未启用（WB-7A 报告已披露）。
5. **WB-5 中栏未接入事件卡**；真实 UI 仅在右栏/worker 内嵌验证。
6. **环境迁移半应用**：本次手工补跑；`schema_migrations.skipped_object_errors=2` 历史记录保留，未改；后续部署需检查迁移记录与实际 schema 一致性。
7. **未 push**；master 合并为本地 fast-forward。

## 7. 下一步

- 先签 WB-6 D1-D8/D10；再按 WB-7（AgentRun 读模型/事件归属）→ WB-8（delegate/结果）→ WB-10/9/11/12/13 推进 Stage B。
- 可选：扩 `ConversationPanel.vue` 白名单，把 WB-5 事件卡接入中栏 ThinkingChain。
- 部署/迁移流程建议增加「migration 记录 vs 实际表结构」自检，避免再次半应用。
- 关键事件 fail-closed 切换仍需显式产品裁决（W-D7 验收后）。

## 8. G-B2 补充闭合（worker run_id）

- 提交：`88ffd62 fix(ag): worker state 携带 run_id（事件幂等前置）`；新增 `test_worker_subtask_state_carries_run_id`。
- 复验 E2E：task `10714171343`，children `10714171344/45`，parent `done`，decompose 200/2，supervise 200，session 事件 62。
- DB 证据：两孩子的 `tool_call_started` / `completion_decided` 均带各自 run_id（如 `1a455e3a...` / `0fa610a1...`），`run_id IS NULL` 计数 = 0。
- 残留：Java 侧 `task_step_finished` 仍 `run_id=NULL`（Java 回调路径），不属于 worker state；WB-7/WB-8 统一回调时处理。