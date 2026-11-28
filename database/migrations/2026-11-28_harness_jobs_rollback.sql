-- ============================================================================
-- H3A-J · 回滚：Harness Job 控制面（harness_jobs）
-- ============================================================================
-- 日期   ：2026-11-28
-- 对应   ：database/migrations/2026-11-28_harness_jobs.sql
-- 范围（严格反向）：
--   只删除本迁移新建的 harness_jobs 一张表；不触碰 tasks/task_runs/task_events 等既有表。
-- 风险与纪律：
--   - 本表是后台 Job 的唯一真源：删除后**在跑的 Job 记录全部丢失**，
--     旧 worker 的迟到上报将因表不存在而失败（fail-closed），不会污染其它表；
--   - **仅人工演练**执行（迁移执行器不会自动跑 *_rollback.sql）；
--   - 执行前先备份：mysqldump 导出 harness_jobs（若需保留审计证据，导出后存档）；
--   - 生产回滚的**首选**是开关：verbot.harness.jobs.enabled=false（Java 创建 503、
--     租约清扫停止），保留表与数据；本脚本只在「确认不再需要 Job 数据」时使用。
-- 幂等：DROP TABLE IF EXISTS，可重复执行。
-- ============================================================================

SET NAMES utf8mb4;

DROP TABLE IF EXISTS harness_jobs;