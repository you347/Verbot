-- ============================================================================
-- CLC-R1 W0-A 回滚：memory_vector_sync 与 memory_vectors.source_version
-- ============================================================================
-- 日期   ：2026-12-02
-- 依据   ：database/migrations/2026-12-02_memory_vector_sync.sql
-- 纪律   ：只删本卡新增对象；不触碰 memory_vectors 其它列/行/唯一键/索引，
--          不触碰 global_memories 与其它任何表。
--          执行前确认没有在途同步（memory_vector_sync.status <> 'done'）。
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS memory_vector_sync;

ALTER TABLE memory_vectors
  DROP COLUMN source_version;
