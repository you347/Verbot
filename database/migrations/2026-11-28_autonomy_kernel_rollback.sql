-- ============================================================================
-- K-C · 回滚：Autonomy Kernel 契约表
--          （agent_goals / agent_inbox / agent_policies / agent_outbox）
-- ============================================================================
-- 日期   ：2026-11-28
-- 对应   ：database/migrations/2026-11-28_autonomy_kernel.sql
-- 范围（严格反向）：
--   只删除本迁移新建的四张表；不触碰 users/tasks/task_runs/harness_jobs 等既有表。
--   四表之间没有物理外键，DROP 顺序仅为可读性（先 outbox/inbox，后 goals/policies）。
-- 风险与纪律：
--   - 删除后目标/事件/策略/投递记录全部丢失；K-J1/K-J2/K-S 已接线时，
--     相关 API 会因表不存在而失败（应按 503 处理，不得伪造成功）；
--   - **仅人工演练**执行（迁移执行器不会自动跑 *_rollback.sql）；
--   - 执行前先备份：mysqldump 导出四张表（若需保留审计/目标证据，导出后存档）；
--   - 生产回滚的首选是开关：verbot.autonomy.enabled=false（调度/执行旁路），
--     保留表与数据；本脚本只在「确认不再需要 Kernel 数据」时使用。
-- 幂等：DROP TABLE IF EXISTS，可重复执行。
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS agent_outbox;
DROP TABLE IF EXISTS agent_inbox;
DROP TABLE IF EXISTS agent_policies;
DROP TABLE IF EXISTS agent_goals;