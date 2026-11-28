# R-07 · Harness Phase 0 地基（thread_id / run 维度 / stop 确认 / usage / 输出过滤）

- 依据：`doc/电子规划/ag/design/Agent-Harness-执行面设计.md` §8.1、§11.5/11.6、§14 Phase 0、§15.5；`doc/audit_2026-11-27/99-final-audit-report.md` A2-13/A6b-04/A5-02/A2-12；`10-remediation-upgrade-plan.md` v1.1 W10.0。
- 基线：master `79575f4`；Batch 1；**Lane P 的第一个写者、Lane J 的第一个写者、DB 迁移的第一个写者**。
- 角色：Java 控制面工程师 + Python 执行面工程师（卡内双泳道；各写各的白名单）。
- 依赖：无；R-01/R-02/R-03 必须在本卡 Python/Java 合并后再动对应文件。

## 1. 目标

把 Harness 设计 Phase 0 的"契约与安全地基"落地，为后续 Job/恢复/缓存提供稳定坐标：

1. **主图 thread_id 任务级隔离**：`task:{task_id}` / worker `task:{task_id}:worker`，legacy 只读回退；正常终态清理 Redis 面包屑。
2. **task_steps 增加 run 维度**：`run_id` + `(task_id, run_id, step_order)` 唯一键，重试不覆盖历史。
3. **stop 确认语义**：`tasks.stop_requested_at/stop_confirmed_at/stop_error`，区分"已请求/已确认/失败"；前端后续只在 confirmed 显示"已安全停止"。
4. **usage 可计量**：`llm_usage` 增 `run_id/cached_input_tokens/cache_creation_input_tokens/cache_report_status/tool_cache_hits`；未知不得写 0。
5. **Effect dead 守卫**：`mark_dead` 补 owner 守卫（generation 已有）。
6. **Output API 过滤**：`GET /api/v1/outputs` 支持 `task_id`（`job_id` 预留，H1 启用），前端不再拉 100 条后浏览器过滤。
7. **契约测试**：Python schema / OpenAPI / Java DTO / 前端类型的最小一致性门禁（R-06 拾取）。
8. **常量一致**：`ai-python/app/main.py:47` `PROJECT_PHASE` 从 "P0" 改为与 README 一致的 "P4"。

### 非目标（硬边界）

- **不做 Harness Phase 1~4**：无 `harness_jobs`、无 spool、无 cursor API、无 JobStore、无自动恢复、无缓存实现。
- 不改工具执行内核/异常（R-01）、计划决策（R-02）、权限默认值（R-03）。
- 不改 Effect 的 resume 重放（H3）；本卡只补 dead owner 守卫。
- 不改前端页面布局；Output 过滤只加 API 参数与测试，前端适配归 W4/H1。
- 不改模型/提示词/语音链路。

## 2. 现状与证据

- `orchestrator.py:1387-1408`：主图 `thread_id = session_id`，worker 为 `session_id:task_id`。
- `database/schema.sql:252-271`：`task_steps` 无 `run_id`，仅 `(task_id, step_order)` 索引。
- `database/schema.sql` `tasks` 无 stop 确认列（grep 无命中）。
- `database/schema.sql` `llm_usage` 无 cache 字段（`grep cached` 无命中）。
- `effects.py:543-559`：`_mark_dead_sync` 有 `generation` 条件，**无 owner 条件**；`fail/retry` 已用 `_lease_guard(owner)`。
- `OutputController/OutputService` 列表无 `task_id` 过滤（A6b/A5-10 相关）。
- `main.py:47`：`PROJECT_PHASE = "P0"`。
- `contracts/events/canonical-events.yaml` 存在；Java `EventRegistry` 为事件白名单。
- A3 证据：`task_steps` 写入带 run_id 的调用存在（`_report_task_step(run_id=...)`），但 DB 未存 → 需要落列才不丢。

## 3. 改动设计

### 3.1 thread_id（Python）

```python
def _task_thread_id(...):
    if task_id is not None:
        return f"task:{task_id}:worker" if worker else f"task:{task_id}"
    # legacy：仅当 task_id 缺失（旧调用/测试）→ 原规则
    if session_id:
        return f"{session_id}:worker" if worker else session_id
    ...
```

- 新任务一律任务级；`legacy:{user}:{agent}:{task}` 与 session 级只用于**读取旧 checkpoint**（resume 时按面包屑中的旧 thread 回退一次），不得新写。
- `_task_thread_id` 增加可选 `legacy_thread_id` 参数或 helper：`_restore_ctx_breadcrumb` 记录旧 thread；resume 时优先旧 thread，成功后下一任务用新规则。
- 终态（done/error/cancelled）删除 `orchestrator:ctx:{task_id}` 面包屑；`_mark_task_cancelled`/`_handle_task_error`/persist 成功三处。
- 短期记忆仍按 `session:agent:{user}:{agent}:s:{session}`，不动。

### 3.2 task_steps.run_id（DB + Java + Python）

- 迁移：
  ```sql
  ALTER TABLE task_steps ADD COLUMN run_id VARCHAR(36) DEFAULT NULL AFTER task_id;
  -- 历史重复清理（先查后删/保留最新，由迁移前的诊断脚本输出）
  ALTER TABLE task_steps DROP INDEX idx_task_steps_task_id_step_order;
  ALTER TABLE task_steps ADD UNIQUE KEY uk_task_steps_run_order (task_id, run_id, step_order);
  ```
  - 历史行 `run_id` 为 NULL 时唯一键允许多行（MySQL 唯一索引对 NULL 不冲突）；新行必须非空（应用层校验）。
  - rollback 反向；`database/schema.sql` 同步。
- Java：`TaskStep` 实体/DTO/Insert/查询加 `run_id`；`TaskStepData` 返回；测试。
- Python：`_report_task_step` 已有 run_id，确保回调 payload 带 `run_id` 且 Java 不丢；空 run_id 时 WARN 不伪造。

### 3.3 stop 确认（DB + Java）

- `tasks` 加 `stop_requested_at DATETIME NULL`、`stop_confirmed_at DATETIME NULL`、`stop_error VARCHAR(255) NULL`。
- `TaskServiceImpl.stop`：
  - 进入时写 `stop_requested_at=NOW()`；
  - Python stop 成功后写 `stop_confirmed_at=NOW()`（现有 best-effort 路径保留）；
  - Python 调用异常写 `stop_error`，状态仍按现有语义收口（不新增"假成功"）。
- `TaskActionData`/详情返回三字段；前端后续（W4.2）使用；旧客户端忽略。
- 与 R-02 的 reject 区分：reject 不走 stop；本卡只改 stop 路径。

### 3.4 usage 字段（DB + 回调）

- `llm_usage` 加：`run_id VARCHAR(36) NULL`、`cached_input_tokens INT NULL`、`cache_creation_input_tokens INT NULL`、`cache_report_status VARCHAR(16) NULL`（reported/not_reported/unsupported）、`tool_cache_hits INT NULL`。
  - 注意：现有 `cache_hits INT NOT NULL DEFAULT 0`（`schema.sql:642`）保留兼容，**不得改语义/回填**；`tool_cache_hits` 是新列，两者不混用（Harness §9.1）。
- Python `java_callback.report_usage` 透传：`run_id`、从 `usage_metadata.input_token_details.cached_tokens` 解析（缺失 → `not_reported`，**不写 0**）；`tool_cache_hits` 暂 NULL（H4）。
- Java `CallbackUsageRequest`/实体/写入加字段；`UsageService` 查询返回 null 而非 0；测试。
- 契约：`contracts/openapi/java-api.yaml` 的 usage schema additive；canonical events 若有用量事件则同步（没有则不动）。

### 3.5 Effect dead owner 守卫（Python）

- `mark_dead(kind, key, generation, error, *, owner: Optional[str]=None)`；`_mark_dead_sync` 用 `_lease_guard(owner)`（与 fail/defer 一致）。
- 更新调用方（`services/java_callback.py` / Effect 队列内部）传当前 owner；无 owner 的旧调用保持兼容（不加守卫，仅 generation）。
- 单测：旧 worker 标 dead 被拒；新 worker 成功。

### 3.6 Output API 过滤（Java）

- `GET /api/v1/outputs` 增可选 `task_id`（Long）；`job_id` 参数预留但 H1 前返回 400 `job_filter_not_ready` 或忽略（二选一，写进契约；推荐忽略并 WARN，不破坏旧前端）。
- SQL 在归属校验后追加 `AND task_id=?`；分页不变；索引检查（outputs.task_id 已有？若无则迁移加索引）。
- 归属：只能查自己任务；越权 404。
- 契约 `java-api.yaml` 参数 additive；Java controller/service/测试。

### 3.7 契约测试 + 常量

- 新增/扩展 `scripts/check_contracts.py`（R-06 已有骨架）：本卡补 usage/stop/task_steps 字段与 OpenAPI/DTO 对照。
- `main.py:47` 改 `PROJECT_PHASE = "P4"`（与 README 当前阶段一致；不写"已完成"）。
- 更新 `doc/文档索引与效力等级.md` 中阶段/表数由 R-05 负责，本卡不改文档。

## 4. 可写白名单

- DB：`database/schema.sql`、`database/migrations/2026-11-27_harness_phase0.sql` + rollback（一个迁移含 task_steps/tasks/llm_usage/outputs 索引）；`database/migrations/2026-11-27_harness_phase0_diag.sql`（可选只读诊断，不自动执行）。
- Java：`backend-java/src/main/java/com/verbot/task/**`（TaskStep/Task/TaskService/stop 相关）、`callback/**`（Usage DTO/entity/service）、`output/**`（列表过滤）、`event/**`（EventRegistry 如需）、对应测试。
- Python：`ai-python/app/core/orchestrator.py`（仅 `_task_thread_id` 1387-1408、终态面包屑清理 2310-2350/1731-1863、`_report_task_step` run_id）、`app/core/effects.py`（mark_dead）、`app/services/java_callback.py`（usage/stop payload）、`app/main.py:47`、`tests/**`。
- 契约：`contracts/openapi/java-api.yaml`（usage/stop/output 参数）、`contracts/events/canonical-events.yaml`（若新增事件）。
- 报告：`doc/电子规划/ag/report/R-07-报告.md`。
- **不改**：`harness_jobs`/spool/JobStore（H1）；`app/tools/**`（R-01）；`permission_policy`/config 默认值（R-03）；计划契约（R-02）；前端页面；worktrees。

## 5. 已知陷阱

1. thread_id 一改，**在飞任务**的旧 checkpoint 找不到；必须先做 legacy 回退（面包屑记旧 thread），否则重启/确认全部 404。
2. 同 session 的两个新任务不能共享 checkpoint；短期记忆仍共享 session 键是**有意**的，不要一起改。
3. `task_steps` 唯一键在历史重复数据上会失败；先跑诊断 SQL（同 task/run/order 重复），保留最新/合并，再建索引；不要静默删生产数据。
4. MySQL 唯一索引对 NULL 不冲突：历史 run_id=NULL 行可共存；新写入必须非空，否则唯一键失效。
5. stop 是 best-effort：Python 可能已无上下文；`stop_confirmed_at` 只能在确认后写，不能提前写"假成功"。
6. usage 的 `cached_tokens` 字段因供应商而异；解析不到就 `not_reported`，**禁止默认 0**（会污染成本报表）。现有 `cache_hits` 列是旧口径（NOT NULL DEFAULT 0），不要拿它当 cached tokens，也不要回填历史行。
7. `mark_dead` 已有 generation 守卫；加 owner 时不要破坏旧调用（owner 默认 None 不加守卫）。
8. Output 过滤必须叠加 owner 校验；只按 task_id 查会 IDOR。
9. `PROJECT_PHASE` 是自报字段；改 "P4" 要与 README 一致，不要写成 "P4 已验收"。
10. EventRegistry/WS/Python semantic 白名单是三方；新增事件必须三处同步 + 测试，否则事件被丢弃。
11. 本卡不启用 Harness 开关；`harness.jobs.enabled` 仍 false。
12. 与 R-02 的 `task_plan_steps` 不同表：计划（打算）vs 实际步骤（执行日志），不要合并。

## 6. 验收（V-1..V-8）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 新任务 thread_id=`task:{id}`；同 session 两任务无状态串扰；旧任务可 legacy 续跑一次 | 单测 + checkpoint 断言 |
| V-2 | 终态后 Redis 面包屑删除；重启不残留 | Redis 查询 |
| V-3 | 重试任务 `task_steps` 按 run 分开，历史不被覆盖；唯一键生效 | DB 查询 + Java 测试 |
| V-4 | stop 请求/确认/失败三字段按真实结果写入；异常不写 confirmed | Java 测试 |
| V-5 | usage cache 字段：缺失=`not_reported`，不写 0；`run_id` 落库 | 回调测试 + DB |
| V-6 | 旧 worker `mark_dead` 被 owner 守卫拒绝 | 单测 |
| V-7 | `GET /outputs?task_id=` 只返回本任务且归属校验；越权 404 | Java 测试 |
| V-8 | 契约测试通过；`PROJECT_PHASE="P4"` | `scripts/check_contracts.py` / grep |

## 7. 测试与停手

- Java：`mvn -Dtest=TaskStep*Test,TaskService*Test,CallbackUsage*Test,Output*Test test`；Python：`pytest tests/test_p45_session_context.py tests/test_orchestrator.py -k "thread or resume or breadcrumb" tests/test_effect_queue.py`；迁移在测试库跑 up/down。
- 真 E2E（重启续跑、同 session 双任务）由主控在维护窗口执行；Lane 不重启服务、不手工改生产库。
- **停手**：需要 Harness Phase 1 表/Job/spool；需要改计划/工具/权限；迁移发现不可安全清理的重复数据；需要改前端；需要新事件但三方无法同步。
- 报告含：迁移 SQL 与回滚、thread_id 兼容矩阵、stop/usage/输出测试输出、旧 checkpoint 回退证据、未实测项。