-- ============================================================================
-- C3-C · 回滚：工具执行账本（tool_executions / tool_execution_attempts）
-- ============================================================================
-- 日期   ：2026-11-28
-- 对应   ：database/migrations/2026-11-28_tool_ledger.sql
-- 范围（严格反向）：
--   只删除本迁移新建的两张表（先 attempts 后 executions，顺序仅为可读性；
--   两表之间**没有物理外键**）；不触碰 tasks/task_runs/harness_jobs 等既有表。
-- 风险与纪律：
--   - 删除后工具执行审计记录全部丢失；C3-J/C3-P 已接线时，账本写请求会因表不存在而
--     失败（Python 客户端 fail-soft，不阻断工具主链路；Java 侧应按 503 处理）；
--   - **仅人工演练**执行（迁移执行器不会自动跑 *_rollback.sql）；
--   - 执行前先备份：mysqldump 导出两张表（若需保留审计证据，导出后存档）；
--   - 生产回滚的**首选**是开关：tool_exec_ledger_enabled=false（Python no-op），
--     保留表与数据；本脚本只在「确认不再需要账本数据」时使用。
-- 幂等：DROP TABLE IF EXISTS，可重复执行。
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS tool_execution_attempts;
DROP TABLE IF EXISTS tool_executions;