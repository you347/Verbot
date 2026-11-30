-- ============================================================================
-- H3-02 · 恢复策略列（task_run_recoveries.policy）
-- ============================================================================
-- 日期   ：2026-12-02
-- 依据   ：doc/电子规划/ag/design/Agent-Harness-执行面设计.md §8.2/§8.3；
--          doc/后续任务安排-2026-11-29.md §7（H3-02 真实接线）
-- 范围（additive，只增不改）：
--   1) task_run_recoveries 追加 policy 列：恢复策略（短枚举，默认 waiting_input_rehang）；
--   2) H3-02 只允许 waiting_input_rehang；白名单由 Java TaskRunRecoveryService 与
--      RecoveryEligibilityService 双重校验；
--   3) 既有行回填默认值 waiting_input_rehang（H3-01 仅登记恢复意图，未执行其它策略）。
-- 明确不做：
--   - 不回填 target/source 语义，不改状态机与唯一键；
--   - 不改 tasks/task_runs/task_mandates/Python/前端。
-- 执行纪律：
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行报 1060（预期保护，不产生半套结构）；
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 回滚：见同目录 2026-12-02_task_run_recoveries_policy_rollback.sql（人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE task_run_recoveries
  ADD COLUMN policy VARCHAR(32) NOT NULL DEFAULT 'waiting_input_rehang'
    COMMENT '恢复策略（H3-02 白名单：仅 waiting_input_rehang）' AFTER reason,
  ADD KEY idx_task_run_recoveries_policy_source (policy, source_run_id);

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 新列：
-- SELECT column_name, column_type, is_nullable, column_default
--   FROM information_schema.columns
--  WHERE table_schema = DATABASE() AND table_name = 'task_run_recoveries'
--    AND column_name = 'policy';
-- 2) 索引：
-- SHOW INDEX FROM task_run_recoveries WHERE Key_name = 'idx_task_run_recoveries_policy_source';
-- 3) 既有行默认值：
-- SELECT policy, COUNT(*) FROM task_run_recoveries GROUP BY policy;