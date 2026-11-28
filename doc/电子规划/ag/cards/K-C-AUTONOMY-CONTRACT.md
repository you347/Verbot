# K-C Autonomy Kernel 契约与迁移

## 目标

按 `R-Batch4-AA-Kernel-规划.md` §2-§5 冻结 `agent_goals/agent_inbox/agent_policies/agent_outbox` 表、API、事件与配置；additive。

## 允许修改

- `database/migrations/2026-11-28_autonomy_kernel.sql` + `_rollback.sql`
- `database/schema.sql`
- `contracts/openapi/java-api.yaml`（autonomy 用户/内部路径与 schema）
- `contracts/events/canonical-events.yaml`（goal/inbox/outbox 事件）
- 报告 `doc/电子规划/ag/report/K-C-报告.md`

## 禁止修改

- Java/Python/前端代码；不改既有表/事件语义；不建 agent_proposals 表。

## 表/约束

严格按规划 §2：4 张表、索引、唯一键；`dedupe_key` 唯一；`agent_goals` 状态/版本；`agent_inbox` 租约；`agent_outbox` 投递状态。
提案使用 `agent_inbox.event_type='proposal'`；同 goal pending proposal 唯一性由服务层保证（不在 DB 强制唯一，避免与普通事件冲突）。

## API

用户 JWT：goals 列表/创建/详情/PATCH；inbox 列表/decision；outbox 列表；policies GET/PUT；overview；pause-all/resume-all。
内部：inbox events/claim/ack；outbox messages/mark-sent/mark-failed。字段按规划 §3。
公共 DTO 不暴露内部 claim/lease 字段。

## 事件

14 个事件（goal_* 6、inbox_* 4、outbox_* 4），producer=java，payload 只存 id/枚举/长度/哈希。

## 自检

- YAML/OpenAPI 解析；schema 表数量与测试同步（当前 39 → +4 = 43，需同步 `test_session_contract.py` 期望值/表名）。
- 迁移应用 verbot/verbot_test 两遍幂等；记录输出。
- `git diff --check`。

## 报告

表/索引/API/事件/配置清单、迁移输出、自检、未决。