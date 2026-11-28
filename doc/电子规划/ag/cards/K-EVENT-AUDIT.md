# K-EVENT Autonomy 审计流隔离

## 问题

K-J1/J2 将 goal/inbox/outbox 事件写入 `task_events` 的哨兵 `task_id=0`，所有用户共享 stream 0，缺少用户隔离与任务归属，K-G 判定为阻塞。

## 目标

新增 `agent_events` 审计表（按 user_id 隔离），autonomy 服务改用它；不再写 task_id=0。

## 允许修改

- `database/migrations/2026-11-29_agent_events.sql` + `_rollback.sql`、`database/schema.sql`
- `backend-java/.../autonomy/event/**`（新 AgentEventStore）
- `autonomy/goal|inbox|outbox` 的事件 append 辅助（仅替换 EventStore 调用）
- 相关测试；`ai-python/tests/test_session_contract.py`（表数 43→44）
- 报告 `doc/电子规划/ag/report/K-EVENT-报告.md`

## 禁止修改

- 契约语义/既有表语义、调度器、Python/前端、EventRegistry 事件名。

## 表

```text
agent_events(id PK, user_id, event_type, goal_id NULL, inbox_id NULL,
outbox_id NULL, payload_json, semantic_key, created_at)
索引 (user_id,created_at)、(event_type,created_at)、(goal_id)
```

## 实现

- `AgentEventStore.append(userId,eventType,payloadJson,semanticKey,goalId,inboxId,outboxId)`；同事务；事件名必须已登记（EventRegistry.isKnown），payload 短。
- goal/inbox/outbox 的 append 辅助改用它；删除 EventStore 依赖/哨兵 SYSTEM_TASK_ID。
- 测试：goal/inbox/outbox 事件落在 agent_events 且 user_id 隔离；task_events 无 task_id=0 新行；既有业务测试仍绿。
- 迁移应用 verbot/verbot_test 两遍幂等；schema 表数 44。

## Gate

`mvn -q -Dtest='AutonomyGoal*Test,AutonomyInbox*Test,AutonomyOutbox*Test,AutonomyScheduler*Test,EventRegistryContractTest' test`；Python `test_session_contract`；报告。