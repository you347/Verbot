-- ============================================================================
-- K2-TRIGGER 回滚：task_runs 移除 goal_id/trigger_type/autonomy_level
-- ============================================================================
-- 日期   ：2026-11-29
-- 依据   ：doc/电子规划/ag/cards/K2-TRIGGER.md
-- 纪律   ：本脚本仅用于人工演练/回滚；执行前确认无自主任务追溯依赖。
--          先删索引再删列（MySQL 8 可 INSTANT 删列，但索引需显式清理）。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE task_runs
  DROP KEY idx_task_runs_goal,
  DROP COLUMN autonomy_level,
  DROP COLUMN trigger_type,
  DROP COLUMN goal_id;