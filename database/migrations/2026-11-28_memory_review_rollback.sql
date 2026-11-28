-- ============================================================================
-- R-09J · 全局记忆审核回滚
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/R-09-MEMORY-GOVERNANCE.md §设计
-- 范围：仅撤销 2026-11-28_memory_review.sql 的结构变更，不动其它列/表。
-- 顺序：与正向迁移相反（先删复合索引，再删三列）。
-- 注意：
--   - 回滚会丢失全部 review_status / approved_by / approved_at 数据（不可恢复），执行前须备份；
--   - 回滚后 AI 抽取的新记忆将无法与旧行区分（Java/Python 须同步回退到不读/不写这些列，
--     否则会报 Unknown column）；
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控按需执行。
-- ============================================================================

ALTER TABLE global_memories
  DROP INDEX idx_global_memories_user_review_status,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN review_status;