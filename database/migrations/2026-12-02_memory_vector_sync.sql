-- ============================================================================
-- CLC-R1 W0-A · 共享记忆向量同步箱与索引版本列（additive）
-- ============================================================================
-- 日期   ：2026-12-02
-- 依据   ：doc/电子规划/ag/design/CLC-R1-升级修复/01-记忆生命周期一致性.md §4.1
--          doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md §4.1
-- 范围（只增不改）：
--   1) 新建 memory_vector_sync：共享记忆向量同步箱，字段与 01 §4.1 完全一致；
--      只存 user_id/memory_id/action/content_version/状态与调度信息，不存正文；
--   2) memory_vectors 追加 source_version：来源记忆版本（同步幂等与防陈旧覆盖），
--      NOT NULL DEFAULT 0（既有行回填 0，随后由 Python 内部同步端点维护）。
-- 边界：
--   - 不建物理外键（与 agent_events/task_run_recoveries 同风格：归属只做逻辑校验）；
--   - 不改 memory_vectors 既有列/唯一键/索引，不改 global_memories；
--   - 写权归属：memory_vector_sync 由 Java 在业务事务内写；memory_vectors.source_version
--     由 Python 内部同步端点维护（Java 不直接读写 memory_vectors）。
-- 幂等（重复执行保护）：
--   - 表：CREATE TABLE IF NOT EXISTS —— 重复执行不报错、不产生半套结构；
--   - 列：MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行报 1060（预期保护）；
--     若上一次在「建表成功、加列失败」处中断，重跑时建表为无操作、加列继续，最终收敛；
--   - db_migrate 执行器以 schema_migrations 登记已应用文件（1050/1060 在
--     DEFAULT_TOLERATED_CODES 内按已应用对齐），正常路径不会重复执行。
-- 回滚   ：见同目录 2026-12-02_memory_vector_sync_rollback.sql（只删本卡新增对象）。
-- 执行纪律：
--   - 文件内不含 USE；目标库由命令行/环境指定；
--   - 本卡只在隔离 MySQL 演练，不触碰生产/共享库。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) memory_vector_sync：共享记忆向量同步箱（字段逐项对齐 01 §4.1）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS memory_vector_sync (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id          BIGINT UNSIGNED NOT NULL,
  memory_id        BIGINT UNSIGNED NOT NULL,
  action           VARCHAR(16) NOT NULL COMMENT 'upsert/delete',
  content_version  INT NOT NULL COMMENT 'global_memories.version 快照',
  status           VARCHAR(16) NOT NULL DEFAULT 'pending'
                   COMMENT 'pending/inflight/done/dead',
  attempts         INT NOT NULL DEFAULT 0,
  next_attempt_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_error_code  VARCHAR(64) DEFAULT NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_vector_sync (user_id, memory_id, action, content_version),
  KEY idx_memory_vector_sync_due (status, next_attempt_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='共享记忆向量同步箱（只存坐标，不存正文）';

-- ----------------------------------------------------------------------------
-- 2) memory_vectors.source_version：来源记忆版本（幂等与防陈旧覆盖）
-- ----------------------------------------------------------------------------
ALTER TABLE memory_vectors
  ADD COLUMN source_version INT NOT NULL DEFAULT 0
    COMMENT '来源记忆版本（同步幂等与防陈旧覆盖）' AFTER content_preview;

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表结构：
-- SHOW CREATE TABLE memory_vector_sync\G
-- 2) 唯一键与扫描索引：
-- SELECT index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index)
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'memory_vector_sync'
--  GROUP BY index_name;
-- 3) 新列：
-- SELECT column_name, column_type, is_nullable, column_default
--   FROM information_schema.columns
--  WHERE table_schema = DATABASE() AND table_name = 'memory_vectors'
--    AND column_name = 'source_version';
-- 4) 幂等复核：整段脚本再执行一次，建表为无操作、加列报 1060（预期保护）。
