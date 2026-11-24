# WB-19 · 团队模板 / 历史与成本（Stage C3，可选）

- 依据：`AG-StageC-决策包.md` C-D11、`AG-StageC-派发说明.md` §2；用户已同意启动 WB-19。
- 前置：C1/C2 全部验收（WB-14..WB-18 已合）。
- 基线：master `a4908d8`（开工以 master 为准）。
- 性质：**additive 模板持久化 + 读取复用**；不自动执行、不做市场/OAuth/跨租户、不 drop 用户数据。

## 1. 目标

1. **团队模板**：把已确认的 `team_plan_v1` 保存为个人模板（owner-only），可在新任务中加载/预览，再走既有 confirm 创建成员。
2. **历史/使用**：模板列表返回来源任务、使用次数、最近使用时间；不新增成本核算引擎（成本仍看既有 usage/llm_usage）。
3. **评测/回归**：模板形状/归属/越权/迁移 up/down 用例；C1/C2 团队链路零回归。
4. 全部 additive：不改既有 delegate/supervise/callback/events/WS 形状；不新增 WS/事件类型/任务状态。

## 2. DB（additive，需主控备份后应用）

新增表 `team_templates`（不 drop/不改既有表）：

```sql
id BIGINT UNSIGNED PK AUTO_INCREMENT
user_id BIGINT UNSIGNED NOT NULL
name VARCHAR(100) NOT NULL
description VARCHAR(500) NULL
brief TEXT NULL
plan_json JSON NOT NULL            -- team_plan_v1（成员 agent_id 等原样；使用时再校验）
source_task_id BIGINT UNSIGNED NULL
use_count INT NOT NULL DEFAULT 0
last_used_at DATETIME NULL
is_deleted TINYINT NOT NULL DEFAULT 0
created_at/updated_at DATETIME
KEY idx_team_templates_user (user_id, is_deleted, updated_at)
```

- 迁移：`database/migrations/2026-11-24_team_templates.sql` + 对应 rollback；`database/schema.sql` 同步（additive）。
- **Lane 不执行迁移**；主控备份后应用/回滚演练。
- 表数量契约/注释按仓库习惯同步；不 drop 数据。

## 3. API（additive，owner-only）

- `POST /api/v1/team-templates`：从已确认团队任务保存（请求 `{task_id, name, description?}`；服务端读该任务 `work_reports(status='team_plan')` 快照存 `plan_json`，不信任客户端 plan）。
- `GET /api/v1/team-templates`：分页列表（名称/描述/来源任务/use_count/last_used_at）。
- `GET /api/v1/team-templates/{id}`：详情（含 plan 供预览）。
- `PUT /api/v1/team-templates/{id}`：改 name/description/plan（plan 仍校验 `team_plan_v1` 形态）。
- `DELETE /api/v1/team-templates/{id}`：软删。
- `POST /api/v1/team-templates/{id}/use`：`use_count+1`/`last_used_at`（前端加载模板时调用；owner-only）。
- 使用模板创建团队仍走既有 `POST /tasks/{id}/team-plan/confirm`（前端把模板 plan 填入预览；confirm 端做归属/预算/权限/Agent 校验）。**不新增自动执行端点。**

## 4. 前端（最小）

- `TaskDrawer` 团队弹窗：
  - 确认成功后：「保存为模板」（输入名称/描述）；
  - 「从模板加载」：选择个人模板 → 填入成员/预算/依赖/brief，可编辑后走既有确认；
  - 模板列表显示来源任务/使用次数/最近使用；不重排 IA。
- 可选：`frontend/src/api/teamTemplate.ts`；`VITE_TEAM_ENABLED` 门控沿用。
- 不做模板市场/分享/拖拽编排。

## 5. 可写白名单

- `database/migrations/2026-11-24_team_templates.sql`、`_rollback.sql`、`database/schema.sql`（additive）。
- Java：`backend-java/**/team/**`（新包）或 `task/**` additive controller/service/DTO；对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 前端：`frontend/src/api/task.ts`/新 `teamTemplate.ts`、`components/workbench/TaskDrawer.vue`、必要 vitest。
- 报告：`doc/电子规划/ag/report/WB-19-报告.md`。
- **不改**：events/ws、执行器、delegate、Python（除必要测试）、其它页面。

## 6. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 迁移 up/down 演练通过；schema.sql 同步；不 drop 数据 | 主控真库日志 |
| V-2 | 保存模板：从已确认任务快照落库；未确认/越权拒绝 | API + DB |
| V-3 | 列表/详情/更新/软删 owner-only；越权 404；use_count/last_used | API + 单测 |
| V-4 | 从模板加载 → 确认 → 3 子任务/run/mandate（复用既有事务） | 真 E2E |
| V-5 | UI 保存/加载可用；C1/C2 面板/控制零回归 | vitest/type-check + DOM |
| V-6 | 零 events/ws/既有协议语义 diff；无市场/OAuth/自动执行 | `git diff` + OpenAPI 清单 |

## 7. 测试与停手

- 定向：Java 模板 CRUD/越权/快照校验；前端 vitest + type-check；不跑全量（主控最后串行）。
- 真 E2E：主控备份后应用迁移 → 保存模板 → 新任务加载 → confirm 建成员 → 回滚演练。
- 停手：需要改既有表/drop 数据、市场/OAuth/跨租户、自动执行、新 WS/事件/状态、与其它 Lane 冲突 → 停并贴证据。