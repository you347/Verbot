-- ============================================================================
-- R-02 · 计划决策契约回滚
-- ============================================================================
-- 日期   ：2026-11-27
-- 依据   ：doc/电子规划/ag/cards/R-02-PLAN-CONTRACT.md §2.4
-- 范围：仅撤销 2026-11-27_plan_contract.sql 的结构变更，不动其它列/表。
-- 顺序：与正向迁移相反（先删对账表，再删 tasks 计划版本两列）。
-- 注意：
--   - 回滚会丢失 plan_hash/plan_version 与 task_plan_steps 已写入的数据（不可恢复），执行前须备份；
--   - 回滚前必须确认 Java/Python 已回退到不写/不读这些列与表的版本，否则会报 Unknown column/table；
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控按需执行。
-- ============================================================================

-- 2) task_plan_steps：整表删除（新表，无历史依赖）
DROP TABLE IF EXISTS task_plan_steps;

-- 1) tasks：删除计划 hash / 版本两列
ALTER TABLE tasks
  DROP COLUMN plan_version,
  DROP COLUMN plan_hash;