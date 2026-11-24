-- ============================================================================
-- WB-19 · 团队模板（C3 可选，additive；个人模板持久化 + 复用）
-- ============================================================================
-- 日期   ：2026-11-24
-- 依据   ：doc/电子规划/ag/cards/WB-19-TEAM-OPS.md §2（探针后冻结字段）、
--          doc/电子规划/ag/AG-StageC-决策包.md C-D11（C3 additive 表 + 迁移/回滚）。
-- 范围（只增不改）：
--   1) 新增 1 张表 team_templates（owner-only 个人团队模板）；
--      plan_json 存确认时的 team_plan_v1 快照（服务端从 work_reports(status='team_plan')
--      读取，不采信客户端提交的 plan）；
--   2) 不修改/删除任何既有表、列、索引、行；不建物理外键（与 P5/P6 增量表一致，
--      归属一致性由 Java 条件写入保证）；
--   3) 软删除 is_deleted=0/1：DELETE 接口只置 1，不做物理删除，不回填历史。
-- 明确不做：
--   - 不做模板市场/分享/跨租户（owner-only；查询一律带 user_id）；
--   - 不新增 team 成员/状态表（成员仍由 tasks + task_runs 派生）；
--   - 不新增 WS/事件类型/任务状态；不自动执行模板（使用仍走既有
--     POST /api/v1/tasks/{task_id}/team-plan/confirm）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在备份后统一执行一次；
--   - MySQL 8 重复执行会报 1050（表已存在，预期保护），不会产生半套结构；
--   - 应用前建议记录基线（模板表为新增，基线行数应为 0）：
--       SELECT COUNT(*) FROM information_schema.tables
--        WHERE table_schema = DATABASE() AND table_name = 'team_templates';
-- 回滚：见同目录 2026-11-24_team_templates_rollback.sql（仅演练库使用）。
-- ============================================================================

CREATE TABLE IF NOT EXISTS team_templates (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '模板ID，主键',
  user_id        BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID（owner-only；无物理外键）',
  name           VARCHAR(100)    NOT NULL COMMENT '模板名称（1~100 字）',
  description    VARCHAR(500)    DEFAULT NULL COMMENT '模板描述（可选，≤500 字）',
  brief          TEXT            DEFAULT NULL COMMENT '团队 brief（取自 team_plan_v1.brief；仅展示/预填）',
  plan_json      JSON            NOT NULL COMMENT 'team_plan_v1 计划快照（服务端从 work_reports 读取并校验后写入）',
  source_task_id BIGINT UNSIGNED DEFAULT NULL COMMENT '来源父任务ID（tasks.id；无物理外键）',
  use_count      INT             NOT NULL DEFAULT 0 COMMENT '被「从模板加载」次数（POST /{id}/use 原子 +1）',
  last_used_at   DATETIME        DEFAULT NULL COMMENT '最近一次使用时间；NULL=从未使用',
  is_deleted     TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0=正常 1=已删除（不做物理删除）',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_team_templates_user (user_id, is_deleted, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='团队模板表（WB-19；owner-only 个人模板）';