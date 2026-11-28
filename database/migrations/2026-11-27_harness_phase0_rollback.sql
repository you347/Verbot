-- ============================================================================
-- R-07 · Harness Phase 0 地基回滚
-- ============================================================================
-- 日期   ：2026-11-27
-- 依据   ：doc/电子规划/ag/cards/R-07-HARNESS-PHASE0.md §3.2~§3.6
-- 范围：仅撤销 2026-11-27_harness_phase0.sql 的结构变更，不动其它列/数据。
-- 顺序：与正向迁移相反（先删索引/列，最后恢复 task_steps 旧普通索引）。
-- 注意：
--   - 回滚会丢失 run_id / stop_* / cache 字段已写入的数据（不可恢复），执行前须备份；
--   - 回滚前必须确认 Java/Python 已回退到不写这些列的版本，否则写入会报 Unknown column；
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控按需执行。
-- ============================================================================

-- 4) outputs：无结构变更（task_id 已有外键自动索引 fk_outputs_task_id，迁移未新增索引）

-- 3) llm_usage：删除 run 归属与缓存计量列
ALTER TABLE llm_usage
  DROP COLUMN tool_cache_hits,
  DROP COLUMN cache_report_status,
  DROP COLUMN cache_creation_input_tokens,
  DROP COLUMN cached_input_tokens,
  DROP COLUMN run_id;

-- 2) tasks：删除 stop 确认三字段
ALTER TABLE tasks
  DROP COLUMN stop_error,
  DROP COLUMN stop_confirmed_at,
  DROP COLUMN stop_requested_at;

-- 1) task_steps：恢复旧普通索引后删除 run_id
ALTER TABLE task_steps
  DROP INDEX uk_task_steps_run_order,
  ADD KEY idx_task_steps_task_id_step_order (task_id, step_order);

ALTER TABLE task_steps
  DROP COLUMN run_id;