-- ============================================================================
-- K-02 · agent_goals 暂停来源正式列（additive）
-- ============================================================================
-- 日期   ：2026-11-30
-- 依据   ：doc/waveb/B3-报告.md §6-1（变更申请，优先）
-- 范围   ：agent_goals 增加 paused_by VARCHAR(16) NULL（user / pause_all）。
--          pause-all 来源不再寄存于 loop_state_json 的保留键 pause_all_paused。
-- 边界   ：只新增列并回填历史标记，不改状态机、不删既有列、不触碰其它表。
--          回滚只删列；loop_state_json 中的旧标记不在回滚时恢复（仅审计内部键）。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE agent_goals
  ADD COLUMN paused_by VARCHAR(16) DEFAULT NULL
    COMMENT '暂停来源：user/pause_all（K-02；NULL=非暂停态或历史数据未标注）'
    AFTER status;

-- 历史回填：旧实现把 pause-all 标记写在 loop_state_json.pause_all_paused=true
UPDATE agent_goals
SET paused_by = 'pause_all'
WHERE status = 'paused'
  AND JSON_UNQUOTE(JSON_EXTRACT(loop_state_json, '$.pause_all_paused')) = 'true';

-- 清理旧保留键（新代码只读 paused_by），未知键保持不变
UPDATE agent_goals
SET loop_state_json = JSON_REMOVE(loop_state_json, '$.pause_all_paused')
WHERE loop_state_json IS NOT NULL
  AND JSON_CONTAINS_PATH(loop_state_json, 'one', '$.pause_all_paused');

-- 校验：
-- SHOW COLUMNS FROM agent_goals LIKE 'paused_by';
-- SELECT status, paused_by, COUNT(*) FROM agent_goals GROUP BY status, paused_by;