# K-J2 Java inbox/policies/outbox（AA-08/AA-10）

## 前置

- K-J1 完成（实体/异常/事件风格可复用）。

## 目标

实现 `agent_inbox`（去重/租约/决策）、`agent_policies`（用户 scope）、`agent_outbox`（入队/投递/死信）API。

## 允许修改

- `backend-java/.../autonomy/inbox/**`、`autonomy/policy/**`、`autonomy/outbox/**`
- 必要 `EventRegistry`（inbox_*/outbox_*）
- `backend-java/src/test/java/com/verbot/autonomy/**`
- 报告 `doc/电子规划/ag/report/K-J2-报告.md`

## 禁止修改

- 契约/迁移/schema、goals 包（K-J1）、Python/前端。

## 实现

1. inbox：
   - 内部 `POST /internal/inbox/events` 按 `dedupe_key=sha256(event_type|source|source_id|user_id)` 去重；重复返回已有行 + deduplicated 事件；
   - `GET pending/available`、`claim`（租约 60s、单赢家）、`ack`；
   - 用户 `GET /autonomy/inbox` + `POST /{id}/decision`（approve/reject/defer，幂等）；
   - 提案唯一：同 goal pending `event_type=proposal` 最多 1（事务内检查）。
2. policies：用户 scope GET/PUT；DND/预算/工具 JSON 校验；默认值。
3. outbox：内部入队（dedupe）、due 查询、mark-sent/mark-failed（attempts/backoff/dead）；用户历史查询。
4. 事件同事务；payload 短字段。
5. 测试：去重/并发 claim/租约/决策幂等/提案唯一/outbox 重试与死信/跨用户 404。

## Gate

`mvn -q -Dtest='AutonomyInbox*Test,AutonomyOutbox*Test,AutonomyPolicy*Test,EventRegistryContractTest' test`；报告/未实测/回滚。