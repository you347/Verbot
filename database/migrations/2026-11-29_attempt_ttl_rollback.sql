-- ============================================================================
-- H2-01 回滚：撤销 tool_execution_attempts 的 attempt TTL 索引
-- ============================================================================
-- 对应正向脚本：database/migrations/2026-11-29_attempt_ttl.sql
-- 只删索引，不动任何行：即使 reaper 已经清理过历史 attempt，本回滚也不恢复
-- 已删除的行（数据删除不可逆，属预期行为）。
-- 执行前提：先把 verbot.tool-exec-ledger.attempt-reaper-enabled 置 false，
--   否则 reaper 仍会按无索引全表扫描的路径继续清理。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE tool_execution_attempts
  DROP INDEX idx_tool_execution_attempts_state_finished;
