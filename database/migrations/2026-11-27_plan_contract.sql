-- ============================================================================
-- R-02 · 计划决策契约（tasks.plan_hash / plan_version + task_plan_steps 对账表）
-- ============================================================================
-- 日期   ：2026-11-27
-- 依据   ：doc/电子规划/ag/cards/R-02-PLAN-CONTRACT.md §2.4 / §3.1；
--          doc/audit_2026-11-27/10-remediation-upgrade-plan.md v1.1 W1
-- 顺序   ：DB Lane D —— R-07（harness_phase0）→ R-03（tool_permission_reason）
--          → R-02（本脚本）。后卡只追加迁移，不改前卡列。
-- 范围（只增不改）：
--   1) tasks 增加计划版本真源：
--      - plan_hash    CHAR(64) NULL    计划规范化 JSON 的 SHA-256（小写十六进制）；
--                                      NULL=无计划/旧任务（确认时跳过 hash 校验，不回填假 hash）；
--      - plan_version INT NOT NULL DEFAULT 0 计划版本，每次生成/编辑 +1（与 plan_hash 同源更新）。
--   2) 新表 task_plan_steps：计划步骤的「执行对账」状态（Python 写，Java 只读详情）。
--      唯一键 (task_id, run_id, step_order) —— 按 run 隔离，重试不覆盖历史；
--      status 取值 pending/done/skipped/failed/extra（extra=计划外实际步骤，尽力匹配，不伪造）。
-- 历史数据：
--   - 旧任务 plan_hash 保持 NULL（不回填假 hash），plan_version 由 DEFAULT 0 覆盖；
--   - task_plan_steps 是全新表，无历史重复行，唯一键可直接随建表创建。
-- 明确不做：
--   - 不改任何既有列类型/可空性/默认值，不重命名既有列；
--   - 不写业务数据（对账行由 Python 执行期 best-effort 写入）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在备份后统一执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行会报 1060/1050（预期保护）；
--   - 回滚：见同目录 2026-11-27_plan_contract_rollback.sql。
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1) tasks：计划 hash / 版本（hash 与 version 必须同源更新，禁止只改一个）
-- ----------------------------------------------------------------------------
ALTER TABLE tasks
  ADD COLUMN plan_hash    CHAR(64) DEFAULT NULL COMMENT '计划规范化 JSON 的 SHA-256（小写 hex；NULL=无计划/旧任务，确认时跳过校验）'
    AFTER plan_steps,
  ADD COLUMN plan_version INT      NOT NULL DEFAULT 0 COMMENT '计划版本：每次生成/编辑 +1（与 plan_hash 同源更新）'
    AFTER plan_hash;

-- ----------------------------------------------------------------------------
-- 2) task_plan_steps：计划 vs 实际对账（按 run 隔离）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS task_plan_steps;
CREATE TABLE task_plan_steps (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '对账行ID，主键',
  task_id             BIGINT UNSIGNED NOT NULL COMMENT '所属任务ID，外键→tasks.id',
  run_id              VARCHAR(36)     DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id）；NULL=无 run 的历史/异常写入',
  step_order          INT             NOT NULL COMMENT '计划内步骤序号（从 1 开始；extra 行沿用实际步骤序号）',
  description         VARCHAR(500)    NOT NULL COMMENT '步骤描述（计划原文；extra 行为实际步骤描述）',
  tool                VARCHAR(50)     DEFAULT NULL COMMENT '计划/实际使用的工具代码；none=不需要工具',
  status              VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT '对账状态：pending/done/skipped/failed/extra',
  evidence_step_order INT             DEFAULT NULL COMMENT '对应的 task_steps.step_order（尽力匹配；未匹配为 NULL）',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_plan_steps_run_order (task_id, run_id, step_order),
  KEY idx_task_plan_steps_task_updated (task_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='计划步骤执行对账表（R-02；Java 只读，Python 写入）';