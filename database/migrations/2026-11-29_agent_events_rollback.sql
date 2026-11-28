-- ============================================================================
-- K-EVENT · agent_events 回滚（人工演练用；默认不执行）
-- ============================================================================
-- 日期   ：2026-11-29
-- 对应   ：database/migrations/2026-11-29_agent_events.sql
-- 范围   ：仅删除本迁移新增的 agent_events 一表；不改 task_events 与其它既有表。
-- 影响   ：Autonomy 审计事件历史随之删除；业务表（agent_goals/agent_inbox/
--          agent_outbox/agent_policies）不受影响，K-J1/J2 服务需先回滚到
--          写 task_events 的旧版本，否则 append 会因缺表而 fail-closed 回滚业务事务。
-- 注意   ：执行前先备份（至少 agent_events 数据快照）：
--          mysqldump ... <db> agent_events > agent_events_backup.sql
-- 执行   ：mysql -uroot <db> < 2026-11-29_agent_events_rollback.sql
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS agent_events;