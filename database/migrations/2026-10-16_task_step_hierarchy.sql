-- ============================================================================
-- 迁移：task_steps 增加分层字段（P2.7 / thinking-chain-spec §12.2）
--
-- 目标字段：
--   parent_step_id  父步骤ID（分层/嵌套；NULL 为顶层）
--   step_type       步骤类型：search/action/subaction/deadend/running/finish
--   tags            步骤标签（文件/来源，如 [{"icon":"ts","label":"router.ts"}]）
--
-- 依据：
--   database/schema.sql（task_steps，已同步为权威全量 DDL）
--   contracts/openapi/java-api.yaml（CallbackTaskStepRequest / TaskStep）
--   contracts/ws/events.md（task_progress）
--
-- 注意：本迁移只能执行一次（ADD COLUMN 非幂等）。
-- 执行：mysql -u root -p --default-character-set=utf8mb4 verbot < database/migrations/2026-10-16_task_step_hierarchy.sql
-- ============================================================================
USE verbot;

ALTER TABLE task_steps
  ADD COLUMN parent_step_id BIGINT UNSIGNED DEFAULT NULL
      COMMENT '父步骤ID（分层/嵌套；NULL 为顶层，P2.7 引入）' AFTER task_id,
  ADD COLUMN step_type VARCHAR(32) NOT NULL DEFAULT 'action'
      COMMENT '步骤类型：search/action/subaction/deadend/running/finish（对齐 thinking-chain-spec §12.2，P2.7 引入）' AFTER description,
  ADD COLUMN tags JSON DEFAULT NULL
      COMMENT '步骤标签（文件/来源，如 [{"icon":"ts","label":"router.ts"}]，P2.7 引入）' AFTER output_result,
  ADD KEY idx_task_steps_task_id_parent (task_id, parent_step_id);

-- 回滚（按需手工执行）：
-- ALTER TABLE task_steps
--   DROP KEY idx_task_steps_task_id_parent,
--   DROP COLUMN tags,
--   DROP COLUMN step_type,
--   DROP COLUMN parent_step_id;