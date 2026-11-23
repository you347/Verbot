-- ============================================================================
-- WB-4 · 定时任务失败可见（scheduled_tasks 增最近一次派发结果）
-- ============================================================================
-- 日期   ：2026-11-23
-- 依据   ：doc/电子规划/ag/cards/WB-4-JOBS.md（W-D3 已批准 / W-D5 首批范围已签）
-- 范围（只增不改）：
--   1) scheduled_tasks 追加 3 列，记录最近一次派发尝试：
--        last_status     varchar(16) NULL  succeeded / failed
--        last_error      varchar(500) NULL 失败原因（Java 截断到 500 字符）
--        last_attempt_at datetime NULL     最近一次尝试时间
--   2) 不改列可空性/类型/索引，不改既有行（历史行三列为 NULL，前端按"未知"展示）；
--   3) 新列全部可空，旧 writer（不写这三列）继续工作。
-- 明确不做：
--   - 不改 next_run_at/last_run_at/last_task_id/run_count 语义；
--   - 不加索引（失败可见是行内展示，不新增查询维度）；
--   - 不回填历史尝试结果（无法从日志还原，不伪造）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在备份后统一执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行会报 1060（预期保护，
--     不会产生半套结构）；
--   - 应用前建议记录基线：SELECT COUNT(*) FROM scheduled_tasks;
-- 回滚：见同目录 2026-11-23_scheduled_tasks_last_status_rollback.sql。
-- ============================================================================

-- 3 列都追加到表尾（MySQL 8 可 INSTANT；不用 AFTER 引用同语句新增列，避免依赖顺序）
ALTER TABLE scheduled_tasks
  ADD COLUMN last_status     VARCHAR(16)  DEFAULT NULL COMMENT '最近一次派发结果：succeeded/failed；NULL=从未派发',
  ADD COLUMN last_error      VARCHAR(500) DEFAULT NULL COMMENT '最近一次派发失败原因（截断≤500字符）；成功时为 NULL',
  ADD COLUMN last_attempt_at DATETIME     DEFAULT NULL COMMENT '最近一次派发尝试时间；NULL=从未派发';