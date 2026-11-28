-- ============================================================================
-- R-09J · 全局记忆审核（global_memories.review_status / approved_by / approved_at）
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/R-09-MEMORY-GOVERNANCE.md §设计；
--          doc/audit_2026-11-27/10-remediation-upgrade-plan.md v1.1 W3.2
-- 顺序   ：R-09J（本脚本）→ R-09P（Python 写 pending）→ R-09F（前端审核区）。
-- 范围（只增不改，additive）：
--   1) review_status VARCHAR(16) NOT NULL DEFAULT 'approved'
--      pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝；
--   2) approved_by  BIGINT NULL  审核人用户ID（逻辑关联 users.id，不设物理外键）；
--   3) approved_at  DATETIME NULL 审核通过时间（仅 approve 写；reject 保持 NULL）；
--   4) 索引 (user_id, review_status)：审核列表与「只读 approved」查询共用。
-- 历史数据：
--   - 旧行由 ADD COLUMN 的 NOT NULL DEFAULT 'approved' 直接回填为 approved，
--     历史共享记忆不会消失（不得迁移为 pending）；
--   - approved_by / approved_at 对旧行保持 NULL（旧数据未经过审核，不伪造审核人）。
-- 明确不做：
--   - 不改既有列类型/可空性/默认值，不重命名列，不动其它表；
--   - 不写业务数据；AI 新行的 pending 由 Java 回调入口写入（代码保证）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控备份后统一执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行会报 1060/1061（预期保护）；
--   - 回滚：见同目录 2026-11-28_memory_review_rollback.sql。
-- ============================================================================

ALTER TABLE global_memories
  ADD COLUMN review_status VARCHAR(16) NOT NULL DEFAULT 'approved'
    COMMENT '审核状态：pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝（R-09；旧行默认 approved）'
    AFTER source,
  ADD COLUMN approved_by BIGINT DEFAULT NULL
    COMMENT '审核人用户ID（R-09；逻辑关联 users.id，不设物理外键；旧行为 NULL）'
    AFTER review_status,
  ADD COLUMN approved_at DATETIME DEFAULT NULL
    COMMENT '审核通过时间（R-09；仅 approve 写，reject 保持 NULL）'
    AFTER approved_by,
  ADD KEY idx_global_memories_user_review_status (user_id, review_status);

-- 说明：ADD COLUMN ... NOT NULL DEFAULT 'approved' 已把既有行回填为 approved，
-- 无需额外 UPDATE（review_status 无 NULL 窗口）。