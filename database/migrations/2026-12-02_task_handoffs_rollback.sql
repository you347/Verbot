-- ============================================================================
-- CLC-R1 W0-B 回滚：task_handoffs
-- ============================================================================
-- 日期   ：2026-12-02
-- 依据   ：database/migrations/2026-12-02_task_handoffs.sql
-- 纪律   ：只删本卡新增对象（task_handoffs 表）；
--          不触碰 tasks / task_steps / task_run_recoveries / tool_result_events
--          等任何既有表、列、索引与数据。
--          执行前确认不再有 handoff 读写（W0-B 只冻结契约，不实现生产/消费）。
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS task_handoffs;
