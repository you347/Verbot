-- ============================================================================
-- LA-2 / LA-07 · 混合检索 FULLTEXT 索引回滚
-- ============================================================================
-- 日期   ：2026-12-20
-- 依据   ：docs/06-learning-adaptation-design.md §6.4 / §19.6 LA-2
-- 范围：仅撤销 2026-12-20_learning_memory_fts.sql 的两个 FULLTEXT 索引。
-- 注意：
--   - 回滚后 Python 混合检索 FTS 路会失败并按 degraded=fts_unavailable 仅用向量路；
--   - 建议同时将 memory_fts_enabled 置 false；
--   - 本脚本只能执行一次（重复执行报 1091，属预期保护）。
-- ============================================================================

ALTER TABLE agent_memories DROP INDEX ft_agent_memories_content;

ALTER TABLE global_memories DROP INDEX ft_global_memories_content;
