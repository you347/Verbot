-- ============================================================================
-- LA-13（可选图谱）· memory_relations 回滚
-- ============================================================================
-- 日期   ：2026-12-22
-- 依据   ：docs/06-learning-adaptation-design.md §6.4 / §19.6 LA-3（LA-13）
-- 范围：仅撤销 2026-12-22_memory_relations.sql 的 memory_relations 表。
-- 注意：
--   - 回滚会丢失全部已沉淀关系记录（记忆表 agent_memories/global_memories 不受影响）；
--   - 回滚后 Java relations 回调/expand 因表缺失失败，Python 侧按 fail-soft 忽略，
--     召回退回向量 + FTS 两路；
--   - 本脚本幂等（DROP TABLE IF EXISTS）。
-- ============================================================================

DROP TABLE IF EXISTS memory_relations;
