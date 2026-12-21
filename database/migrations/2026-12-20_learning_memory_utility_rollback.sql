-- ============================================================================
-- LA-1 / LA-02 · 学习与适应记忆效用回滚
-- ============================================================================
-- 日期   ：2026-12-20
-- 依据   ：docs/06-learning-adaptation-design.md §6.1 / §19.5 LA-02
-- 范围：仅撤销 2026-12-20_learning_memory_utility.sql 的结构变更。
-- 顺序：先删 memory_feedback，再逐列删除 agent_memories / global_memories 的 5 个效用列。
-- 注意：
--   - 回滚会丢失全部效用/计数/反馈审计数据（不可恢复），执行前须备份；
--   - 回滚后 Java/Python 学习反馈相关代码须同步回退（否则会报 Unknown column）；
--   - 本脚本只能执行一次（重复执行报 1091/1051，属预期保护）。
-- ============================================================================

DROP TABLE IF EXISTS memory_feedback;

ALTER TABLE agent_memories
  DROP COLUMN contradict_count,
  DROP COLUMN confirm_count,
  DROP COLUMN last_used_at,
  DROP COLUMN use_count,
  DROP COLUMN utility_score;

ALTER TABLE global_memories
  DROP COLUMN contradict_count,
  DROP COLUMN confirm_count,
  DROP COLUMN last_used_at,
  DROP COLUMN use_count,
  DROP COLUMN utility_score;
