-- ============================================================================
-- K2-LOOP · 目标循环状态（additive）
-- ============================================================================
-- 日期   ：2026-11-29
-- 依据   ：doc/autoagent.md Phase 2/3；R-Batch5 Phase 2 未闭环项
-- 范围   ：agent_goals 增加 loop_state_json，记录最近处理 run、自动续跑次数、
--          无进展计数、证据哈希与判定原因；不改目标状态机与既有列。
-- 边界   ：JSON 由 Java 单写；关闭 loop 开关后保留数据，便于审计和回滚。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE agent_goals
  ADD COLUMN loop_state_json JSON DEFAULT NULL COMMENT 'K2-LOOP 状态：last_handled_run_id/auto_continuations/no_progress_count/last_evidence_hash/verdict/reason';

-- 校验：
-- SHOW COLUMNS FROM agent_goals LIKE 'loop_state_json';
-- SELECT id, loop_state_json FROM agent_goals WHERE loop_state_json IS NOT NULL;
