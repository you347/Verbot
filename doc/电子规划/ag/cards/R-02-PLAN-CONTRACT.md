# R-02 · 计划决策契约（approve / reject / edit + 执行对账）

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` TOP3；A2-10/A5-04/A6b-03；`10-remediation-upgrade-plan.md` v1.1 W1；`contracts/ws/events.md` §5.5；`TaskServiceImpl.confirm` 现状。
- 基线：master `79575f4`；Batch 1；**跨端卡（Java 契约为主笔，Python/前端协同）**。
- 角色：Java 契约/编排工程师（主笔）+ Python 编排工程师 + 前端工程师（卡内三泳道，各自只看自己的白名单）。
- 依赖：**R-07 Python/Java 先合并**（thread_id 任务级隔离、task_steps.run_id）；R-01 先合并（execute 异常矩阵）。本卡 Python 改动在两者之后。

## 1. 目标

把"计划"从提示词建议升级为**带版本、可决策、可对账的契约**：

1. 用户可 **approve / reject / edit / revise（一次）** 四种决策；
2. Java 确认前校验 `plan_hash`，旧计划不能确认；
3. 编辑后的步骤**真正进入执行 state**（不是只落 DB）；
4. 执行结束产出"计划 vs 实际"逐项状态，UI 不再把 1/2 步显示成 100%；
5. 旧客户端（只传 `confirmed`）在兼容期仍可用。

### 非目标（硬边界）

- 不改工具执行内核/异常（R-01）；不改 thread_id/usage/stop 语义（R-07）。
- 不做 Spec/checklist 自动验收（W8，另卡）；不做自动批准只读步骤。
- 不做新的任务状态机；复用 planning/waiting_input/executing/cancelled/error。
- 不改任务列表/详情视觉结构，只在计划弹窗与任务抽屉内加字段。

## 2. 契约冻结（additive，实施前先改 `contracts/**`）

### 2.1 Java 对外

`POST /api/v1/tasks/{task_id}/confirm`（existing，扩展请求体）：

```json
{
  "confirmed": true,
  "decision": "approve|reject|edit",
  "expected_plan_hash": "sha256...",
  "instruction": "可选：拒绝原因/修改意见",
  "modified_steps": [{"order":1,"description":"...","tool":"file_read"}]
}
```

- `decision` 缺省时按 `confirmed` 兼容；`confirmed=false` 且无 decision → reject。
- `edit` 必须带 `modified_steps`；`approve` 可带 `modified_steps`（等价先改后批）。
- 状态守卫保持 `CONFIRMABLE_STATUSES/STOPPABLE_STATUSES` 语义；hash 不符 → 409（40001 + reason_code=`plan_stale`）。

### 2.2 Python 内部

新增 `POST /api/v1/tasks/{task_id}/plan-decision`（`X-Internal-Key`）：

```json
{
  "decision": "approve|reject|edit|revise",
  "plan_steps": [{"order":1,"description":"...","tool":"..."}],
  "instruction": "可选",
  "expected_plan_hash": "sha256...",
  "session_id": "必填"
}
```

- 幂等：同一 `task_id + plan_hash + decision` 10 分钟内只生效一次（Redis SETNX 或 decision_hash 表）。
- 旧 `/input` 保留；plan 挂起时收到自由文本 → 转 `revise`（最多 1 次），不默认确认。

### 2.3 WS

- `plan_review` data 增加 `plan_hash`、`plan_version`；
- 新增 `plan_updated`（同结构，编辑后广播）；
- 拒绝走既有 `task_status`/semantic event，不新造 UI 状态。

### 2.4 DB（additive）

- `tasks.plan_hash CHAR(64) NULL`、`tasks.plan_version INT NOT NULL DEFAULT 0`；
- 新表 `task_plan_steps`：`id/task_id/run_id/step_order/description/tool/status(pending/done/skipped/failed/extra)/evidence_step_order/updated_at`，唯一键 `(task_id, run_id, step_order)`；
- 迁移：`database/migrations/2026-11-27_plan_contract.sql` + rollback；同步 `schema.sql`；只加不删。

## 3. 三端改动

### 3.1 Java（主笔）

- `TaskConfirmRequest` 加 `decision/instruction/expectedPlanHash`；`TaskController.confirm` 透传。
- `TaskServiceImpl.confirm`：
  1. 读 `tasks.plan_hash`，与 `expected_plan_hash` 比对（空 hash 的旧任务跳过校验）；
  2. `edit`：先 `updatePlanSteps`（带版本校验）再调 Python `plan-decision`；
  3. `approve`：调 `plan-decision`；成功后 `advanceStatus(executing)`；
  4. `reject`：调 `plan-decision`（reject）；成功后 `advanceStatus(cancelled)`，写 `error_message=user_rejected_plan`，**不调用 stop**（避免语义丢失）；
  5. 兼容：旧请求无 decision → 走旧路径（文本 confirm/stop），保留 ≥2 个版本。
- `reportPlan` 回调写 hash/version；每次 plan 生成 version+1。
- `task_plan_steps` 的读接口并入任务详情（`GET /tasks/{id}` 返回 `plan_steps` + `plan_progress`），供前端对账。
- **R-02J 缺口补口（R-02J2）**：新增内部回调 `POST /api/v1/callback/tasks/{task_id}/plan-progress`（X-Internal-Key），Python 批量上报对账状态（pending/done/skipped/failed/extra + evidence_step_order），Java 按 `(task_id, run_id, step_order)` 幂等 upsert。没有该写端点，`task_plan_steps` 只有 SELECT，UI 对账无法落库。

### 3.2 Python

- `await_confirmation_node`：
  - `interrupt()` 载荷带 `plan_hash/plan_version`；
  - 解析 decision：`approve/true/确认词` → confirmed；`reject` → `plan_rejected`；`edit/revise` → 更新 `plan_steps`、`plan_revision+1`；
  - 返回 `{plan_confirmed, plan_steps, plan_instruction, plan_hash}`。
- 条件边：confirmed → execute；rejected → `plan_rejected_node`（发通知 + final_output，不执行）；revise → plan_node（带 instruction，最多 1 次；超过保持 waiting 并提示）。
- `submit_user_input`：删除 `confirmed=True` 硬编码；仅显式确认词确认；其它文本转 revise；`/plan-decision` 调 `_resume_task_graph`。
- `execute_node`：
  - **edit 严格门禁（Gate B F 修复）**：`await_confirmation` 在 `decision=edit`（或 approve 携带实际修改）时写入 `plan_strict_tools`（计划内具体工具集合，可为空）与 `plan_instruction`；工具循环在权限/审批前检查，计划外工具一律跳过并回灌，不执行 handler、不写盘、不加 failed 验证；approve 未修改时保持 None（计划仍是指导）。
  - 计划注入保持；`plan_instruction` 注入 system prompt；增加 `plan_progress` 初值（全部 pending）；
  - 工具调用后按 `tool` 匹配下一个 pending 计划步 → done；未匹配 → extra；循环结束剩余 → skipped；
  - 每次状态变化回调 Java `task_plan_steps`（复用 `_report_task_step` 或新回调，best-effort）；
  - 完成闸：存在 `failed` 计划步 → 任务不得 done；`skipped` 必须在最终回复说明。
- 通知：plan rejected/waiting 复用 `report_notification`（W4.2 修复后）。

### 3.3 前端

- `PlanReviewDialog`：显示 `plan_hash/version`；"计划已更新，请重新确认"提示；approve/edit/reject 三按钮；保留现有编辑能力。
- `TaskDrawer`：新增"计划 vs 实际"列表（done/skipped/failed/extra），进度 = 实际状态，不用计划步数。
- `stores/task.ts`/`api/task.ts`：请求体加 decision/expected_plan_hash；`plan_updated` 事件处理；旧字段兼容。
- 不在 JobStore 里放计划状态（Harness H1 独立）。

## 4. 可写白名单

- 契约：`contracts/openapi/java-api.yaml`、`contracts/openapi/python-internal.yaml`、`contracts/ws/events.md`（仅本卡字段）。
- Java：`backend-java/src/main/java/com/verbot/task/**`（confirm/DTO/plan steps/详情）、`callback` 中 plan/usage 相关 DTO（只加字段）；对应测试。
- Python：`ai-python/app/core/orchestrator.py`（仅 await_confirmation/execute 计划对账/submit_user_input/相关 helper）、`app/routers/internal.py`（新端点）、`app/schemas/internal.py`（additive）、`app/schemas/ws_events.py`（plan_updated/字段）、`app/services/java_callback.py`（仅新增 `report_task_plan_progress` 方法）、`ai-python/tests/**`。
- DB：上述一个迁移 + rollback + `database/schema.sql`。
- 前端：`frontend/src/components/PlanReviewDialog.vue`、`components/workbench/TaskDrawer.vue`、`stores/task.ts`、`api/task.ts`、必要 vitest/type-check。
- 报告：`doc/电子规划/ag/report/R-02-报告.md`。
- **不改**：`ai-python/app/tools/**`、`app/safety/**`、`app/core/config.py` 默认值、`app/core/state.py`、`scripts/**`、其余页面。

## 5. 已知陷阱

1. `thread_id` 若不先按 R-07 改成任务级，改 confirm 路径会与 checkpoint 复用叠加，出现串任务；本卡必须在 R-07 之后。
2. Java `confirm` 当前发的是文本 `CONFIRM_MESSAGE`；改结构化后必须保留旧路径兼容，否则旧前端/旧任务无法确认。
3. 编辑后的步骤只落 `tasks.plan_steps` 不会进 LangGraph state；必须在 resume decision 里携带 `plan_steps`。
4. `await_confirmation` 的 `interrupt()` 载荷不是状态真源；`plan_hash` 要在 `plan_node` 生成时算并写 state。
5. 不要用 `asyncio.Event` 或轮询替代 LangGraph `Command(resume=...)`；会重复执行节点。
6. `reject` 不要调用 `stop_task`：stop 会清上下文，丢失"用户拒绝计划"的审计语义；用 resume reject 收口。
7. 自由文本"改成只读"不得直接执行；最多 revise 1 次，避免无限重规划。
8. `plan_version` 与 `plan_hash` 必须同源更新；只改一个会出现"内容变了 hash 没变"的确认漏洞。
9. 计划对账是**尽力匹配**：模型可能跳过/合并步骤；不要为了 100% 对账伪造状态，skipped/extra 必须如实。
10. 前端进度条现在按 `steps.length` 算；改成实际状态后要保留"计划总数"展示，避免用户以为计划被删。
11. 迁移唯一键在历史重复数据上会失败：先 `SELECT` 找重复，按最新 `id` 保留并记录清理，再建唯一索引。
12. 旧任务无 `plan_hash`：跳过 hash 校验，按旧 confirm 路径；不要回填假 hash。
13. **跨语言 canonical JSON 是最大陷阱**：Java 用 Jackson 紧凑序列化（键序 order/description/tool、无空白、不转义非 ASCII）；Python 必须用 `json.dumps(steps, ensure_ascii=False, separators=(",", ":"))` 且重建 `{"order","description","tool"}` 字典（order 1..N、tool 缺省 `none`、description strip/≤500）。不要用默认 `json.dumps`（带空格、`ensure_ascii=True`），否则每次确认都 409。R-02P 必须产出至少一组「steps + plan_hash」跨语言向量，主控用 Java `PlanHashSupport` 复核。

## 6. 验收（V-1..V-8）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | approve：2 步计划 → 2 步均有 done/skipped 状态；任务 done | E2E + `task_plan_steps` 查询 |
| V-2 | edit：把 `file_write` 改成 `file_read` → 实际不写盘；UI 显示编辑后计划 | E2E + 磁盘断言 |
| V-3 | reject：任务 cancelled、无 execute 事件、有通知/审计 | E2E + DB/事件 |
| V-4 | 自由文本"改成只读"：不执行，进入 revise；二次不确认保持 waiting | 集成测试 |
| V-5 | 陈旧 `expected_plan_hash` → 409 `plan_stale`，任务仍 waiting | Java 测试 + E2E |
| V-6 | 旧客户端（只传 confirmed）仍可确认/取消（兼容期） | Java 测试 |
| V-7 | UI 不再出现"计划 2 步、显示 1/1 100%"；skipped 有说明 | 前端 vitest + 截图 |
| V-8 | 契约四方一致（OpenAPI/Pydantic/Java/TS） | 契约测试 |

## 7. 测试与停手

- Java：`mvn -Dtest=TaskService*Test,TaskPlan*Test test`；Python：`pytest tests/test_orchestrator.py -k "plan or confirm or resume"`；前端：`npm run type-check && npm run test:run -- PlanReview`。
- 真 E2E 由主控在 R-07/R-01 合并后执行；Lane 不启动/重启服务。
- **停手**：需要改 thread_id/工具内核/权限（先做前序卡）；需要新增任务状态；需要前端大改布局；旧客户端兼容无法保留；DB 迁移出现历史重复且无法安全清理。
- 报告含：冻结字段清单、迁移与回滚、四态 E2E 原始输出、旧客户端兼容证据、未实测项。