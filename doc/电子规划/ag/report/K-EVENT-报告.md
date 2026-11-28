# K-EVENT 报告：Autonomy 审计流隔离

- 卡：`doc/电子规划/ag/cards/K-EVENT-AUDIT.md`
- 日期：2026-11-29
- 状态：**完成**（原 agent 触达 150 轮上限；代码/测试已收口，本报告由主智能体按现场补写）
- 结论：新增 `agent_events` 按 user_id 隔离，goal/inbox/outbox 不再写 `task_events.task_id=0`；Kernel Java 全量 **EXIT=0**，schema 契约 44 表通过。

## 1. 交付

| 文件 | 内容 |
|---|---|
| `database/migrations/2026-11-29_agent_events.sql` + `_rollback.sql` | 新表（id/user_id/event_type/goal_id/inbox_id/outbox_id/payload_json/semantic_key/created_at + 3 索引） |
| `database/schema.sql` | 同步（44 表） |
| `backend-java/.../autonomy/event/AgentEventStore.java` | 同事务 append；事件名必须 EventRegistry 已登记；payload ≤2048；语义键按 user 隔离 |
| goal/inbox/outbox service | append 辅助改用 AgentEventStore；移除 EventStore/TaskScope/SYSTEM_TASK_ID |
| 测试 | `AgentEventStoreRealDbTest` 4 项；既有 Autonomy 测试更新；`test_session_contract` 44 表 |

## 2. 关键语义

- `agent_events` 按 `user_id` 隔离；同用户同 `(event_type, semantic_key)` 重复投递被吸收（服务层先查后插；无唯一索引，卡未要求）。
- 不再新增 `task_events.task_id=0` / `task_event_streams.task:0`；测试显式断言 0。
- 事件名仍受 EventRegistry/契约约束；payload 短。
- 迁移已应用 verbot/verbot_test 两遍（见 `K-EVENT-迁移输出.txt`）。

## 3. 测试证据

```text
mvn -q -Dtest='Autonomy*Test,EventRegistryContractTest' test
EXIT=0
AgentEventStoreRealDbTest 4/4
Goal 4+9+6+2、Inbox 5+9、Outbox 5+8、Policy 4+6+10、Scheduler 10+9、EventRegistry 2
```

```text
cd ai-python && py -3.14 -m pytest tests/test_session_contract.py -q
14 passed
```

## 4. 残余

- 语义键幂等靠「先查后插」，并发同键可能双行（无 DB 唯一索引）；3C 账本已有唯一键，Kernel 审计可接受，后续可加 `UNIQUE(user_id,event_type,semantic_key)`（需先清理 NULL/重复）。
- K-G 需做真实 API/E2E 与全量 CI；K-S 的 EXECUTE 仍只写 outbox，不创建任务。
- 未 commit/push。