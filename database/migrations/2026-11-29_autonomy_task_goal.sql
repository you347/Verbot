-- ============================================================================
-- K2-TRIGGER · 自主任务可追溯（task_runs 追加 goal_id/trigger_type/autonomy_level）
-- ============================================================================
-- 日期   ：2026-11-29
-- 依据   ：doc/电子规划/ag/cards/K2-TRIGGER.md（AA-15 + AA-09 执行）；
--          doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md §2/§3
-- 范围（additive，只增不改）：
--   1) task_runs 追加 3 列，记录自主创建任务的来源：
--        goal_id        BIGINT UNSIGNED NULL  逻辑关联 agent_goals.id；NULL=非自主任务
--        trigger_type   VARCHAR(32)     NULL  autonomy / 后续触发类型；NULL=非自主任务
--        autonomy_level VARCHAR(8)      NULL  创建时的目标自治等级快照；NULL=未知
--   2) 追加索引 idx_task_runs_goal (goal_id, ended_at)：任务终态触发器按目标/时间扫描；
--   3) 不改任何既有列的类型/可空性/默认值，不改 task_runs 状态机
--      （pending/running/ended 语义零变化），旧 writer 不写新列仍可工作。
-- 明确不做：
--   - 不回填历史 run（无法从日志还原来源，不伪造）；
--   - 不做物理外键（与 agent_goals 同风格：逻辑关联，归属由 Java 服务校验）；
--   - 不改 tasks/task_events/Python/前端。
-- 执行纪律：
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行报 1060（预期保护，不产生半套结构）；
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 回滚：见同目录 2026-11-29_autonomy_task_goal_rollback.sql（人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE task_runs
  ADD COLUMN goal_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '自主任务来源目标ID（逻辑关联 agent_goals.id；NULL=非自主任务）',
  ADD COLUMN trigger_type   VARCHAR(32)     DEFAULT NULL COMMENT '触发类型（autonomy=调度器自主创建；NULL=非自主任务）',
  ADD COLUMN autonomy_level VARCHAR(8)      DEFAULT NULL COMMENT '创建时目标自治等级快照（L0-L3；NULL=未知）',
  ADD KEY idx_task_runs_goal (goal_id, ended_at);

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 结构：
-- SHOW CREATE TABLE task_runs\G
-- 2) 新列（应 3 行）：
-- SELECT column_name, column_type, is_nullable
--   FROM information_schema.columns
--  WHERE table_schema = DATABASE() AND table_name = 'task_runs'
--    AND column_name IN ('goal_id','trigger_type','autonomy_level');
-- 3) 索引（应含 idx_task_runs_goal）：
-- SELECT index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index)
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'task_runs'
--  GROUP BY index_name;
-- 4) 既有行未被改写（新列全为 NULL）：
-- SELECT COUNT(*) FROM task_runs WHERE goal_id IS NOT NULL OR trigger_type IS NOT NULL;