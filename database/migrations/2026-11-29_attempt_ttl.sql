-- ============================================================================
-- H2-01：tool_execution_attempts 过期清理索引（attempt TTL）
-- ============================================================================
-- 日期   ：2026-11-29
-- 对应   ：后端 ToolExecutionAttemptReaper（@Scheduled）与
--         ToolExecutionAttemptMapper#deleteExpiredTerminalAttempts
-- 范围   ：仅新增一个二级索引 (state, finished_at)。不改列、不改语义、不删数据。
--   为什么需要：reaper 的清理谓词固定为
--     state IN ('succeeded','failed','unknown') AND finished_at < now - retention，
--   没有该索引时每轮都退化为全表扫描；而 attempt 是**写多读少的高频表**，
--   全表扫描会随账本增长线性变慢。
--   为什么是这两个列序：state 是等值前缀（三值 IN 可走 range），finished_at 承接范围，
--   两列合起来让「只取够批量的过期行」变成一次索引区间扫描 + LIMIT 提前结束。
-- 执行   ：由 schema_migrations 管理，MySQL 8.0；本脚本不含 USE，不隐式改库。
-- 在线性 ：MySQL 8.0 的 ADD INDEX 默认为 INPLACE + LOCK=NONE，期间不阻塞读写；
--         索引可先建（DDL 立即完成）、后台回填。大表上仍建议低峰执行，
--         且避免与其它 ALTER TABLE 并发（同一表的 DDL 互斥）。
-- 回滚   ：database/migrations/2026-11-29_attempt_ttl_rollback.sql（删该索引）
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE tool_execution_attempts
  ADD INDEX idx_tool_execution_attempts_state_finished (state, finished_at);
