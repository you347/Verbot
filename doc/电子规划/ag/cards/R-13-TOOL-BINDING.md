# R-13 · Office/DayMind 工具绑定与启动自检（A5-01/A2-09）

- 依据：A5-01（Office 3 工具未绑定 Agent）、A2-09（工具注册 vs skills 种子不一致）。
- 角色：Seed/registry 泳道（Python seed/registry + 必要 Java Skills 只读）。
- 依赖：无；可并行。

## 目标
1. 补齐 Office 3 工具与 DayMind 7 工具的 skills 种子/Agent 绑定（默认 demo Agent 可用；不覆盖用户自定义绑定）。
2. 启动自检：Python registry 已注册工具 vs `skills` 表差集告警；新增 `GET /health` 或日志字段 `tool_binding_gaps`（不阻塞启动）。
3. 前端 Skills 页能显示新增工具（若数据来自 skills）；不新增页面。
4. 测试：种子幂等（INSERT IGNORE/ON DUPLICATE）；差集 0；旧库升级不重复。

## 可写
`database/seed.sql` / `database/migrations/2026-11-28_tool_bindings.sql`（+rollback）、`database/schema.sql`（仅注释/索引如需）、`ai-python/app/tools/registry.py`（仅自检 helper）、`ai-python/app/main.py`（health 字段）、`ai-python/tests/**`、报告 `R-13-报告.md`。
**不改**：工具实现、orchestrator、权限、Java 业务、前端页面结构。

## 陷阱
- 不要给所有 Agent 强绑工具；只补 demo/默认 Agent，且保留既有绑定。
- DayMind 已有独立 `seed-daymind-skills.sql`，避免重复/冲突。
- skills.phase 必须与 registry 的 phase 一致（A2-09）。
- 差集自检只告警，不阻断启动。
- health 新增字段 additive，旧前端忽略。

## 验收
- 默认 Agent 工具目录含 Office 3 + DayMind 7；差集 0；seed 幂等；health 字段；单测/迁移临时库；报告。