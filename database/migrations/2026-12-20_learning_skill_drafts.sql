-- ============================================================================
-- LA-3 / LA-12 · 程序性记忆：skill_drafts 技能草案待审核表
-- ============================================================================
-- 日期   ：2026-12-20
-- 依据   ：docs/06-learning-adaptation-design.md §6.5 / §19.6 LA-3
-- 范围（只增不改，additive）：
--   新表 skill_drafts：Reflect 产出的技能草案（pending），须人工审核后生成
--   skills + agent_skills 才可被任务使用；拒绝不改 skills。
-- 约束：
--   - evidence_task_ids JSON 必填（来源任务 ID 数组，≥1）；
--   - required_tools JSON 可空（工具编码数组；必须 ⊆ 该 Agent 可用工具）；
--   - status ∈ pending/approved/rejected/superseded；approved_skill_id 逻辑关联 skills.id；
--   - 不建物理外键（与 memory_feedback / task_handoffs 同风格，归属由 Java 校验）；
--   - 本脚本只能执行一次（重复执行报 1050，属预期保护）；
--   - 回滚：见同目录 2026-12-20_learning_skill_drafts_rollback.sql。
-- ============================================================================

CREATE TABLE IF NOT EXISTS skill_drafts (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id           BIGINT UNSIGNED NOT NULL,
  agent_id          BIGINT UNSIGNED NOT NULL,
  name              VARCHAR(80)     NOT NULL,
  description       VARCHAR(500)    NOT NULL,
  trigger_text      VARCHAR(500)    DEFAULT NULL,
  workflow          TEXT            NOT NULL,
  constraints       TEXT            DEFAULT NULL,
  required_tools    JSON            DEFAULT NULL,
  evidence_task_ids JSON            NOT NULL COMMENT '来源任务 ID 数组（≥1）',
  status            VARCHAR(16)     NOT NULL DEFAULT 'pending'
                    COMMENT 'pending/approved/rejected/superseded',
  approved_skill_id BIGINT UNSIGNED DEFAULT NULL COMMENT '采纳后生成的 skills.id',
  reviewed_by       BIGINT UNSIGNED DEFAULT NULL,
  reviewed_at       DATETIME        DEFAULT NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_skill_drafts_user_status (user_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='程序性经验（技能草案）待审核表';
