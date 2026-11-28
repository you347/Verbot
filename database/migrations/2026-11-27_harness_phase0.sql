-- ============================================================================
-- R-07 · Harness Phase 0 地基（task_steps.run_id / tasks.stop_* / llm_usage 缓存字段 / outputs 索引）
-- ============================================================================
-- 日期   ：2026-11-27
-- 依据   ：doc/电子规划/ag/cards/R-07-HARNESS-PHASE0.md §3.2~§3.6；
--          doc/audit_2026-11-27/10-remediation-upgrade-plan.md §11.2 #1/#2/#5/#7/#8
-- 范围（只增不改语义）：
--   1) task_steps 增加 run 维度：run_id VARCHAR(36) NULL；
--      普通索引 idx_task_steps_task_id_step_order 替换为唯一键
--      uk_task_steps_run_order (task_id, run_id, step_order) —— 重试不覆盖历史。
--      历史行 run_id 全为 NULL：MySQL 唯一索引对 NULL 不判重，历史重复行可共存，
--      **本脚本不删/不改任何历史数据**。唯一性只对新写入（run_id 非空）生效；
--      应用层对空 run_id 只 WARN 落 NULL（legacy 兼容，见 R-07 报告）。
--   2) tasks 增加 stop 确认三字段：stop_requested_at / stop_confirmed_at / stop_error，
--      区分「已请求 / 已确认 / 失败」；不新增任务状态枚举。
--   3) llm_usage 增加 run_id 与供应商 prompt-cache 计量字段：
--      cached_input_tokens / cache_creation_input_tokens / cache_report_status / tool_cache_hits。
--      既有 cache_hits（NOT NULL DEFAULT 0）保留旧口径，**不改语义、不回填**；
--      新字段全部可空，未知保持 NULL（不得写 0 污染成本报表）。
--   4) outputs.task_id 过滤索引：核查结论 = **无需新增**。该列已有外键
--      fk_outputs_task_id 触发 InnoDB 自动创建的索引（索引名即 fk_outputs_task_id，
--      首列 task_id），足以支撑 `WHERE task_id = ?`；重复加索引只会扩大写放大。
--      迁移前后均可用 diag 脚本第 3 段核对。
-- 明确不做：
--   - 不建 harness_jobs / spool / JobStore（H1）；
--   - 不改任何列类型/可空性/默认值，不重命名既有列；
--   - 不清理/合并 task_steps 历史行（诊断见 2026-11-27_harness_phase0_diag.sql）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在备份后统一执行一次；
--   - 执行前先跑 diag 脚本（只读）确认历史重复/索引现状；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS / DROP INDEX IF EXISTS，
--     重复执行会报 1060/1091（预期保护，不会产生半套结构）；
--   - 建议先记录基线：SELECT COUNT(*) FROM task_steps; SELECT COUNT(*) FROM llm_usage;
-- 回滚：见同目录 2026-11-27_harness_phase0_rollback.sql。
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1) task_steps：run 维度（先加列，再换索引；同一 ALTER 内原子完成）
-- ----------------------------------------------------------------------------
ALTER TABLE task_steps
  ADD COLUMN run_id VARCHAR(36) DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id）；NULL=历史/legacy 行（不伪造）'
    AFTER task_id;

ALTER TABLE task_steps
  DROP INDEX idx_task_steps_task_id_step_order,
  ADD UNIQUE KEY uk_task_steps_run_order (task_id, run_id, step_order);

-- ----------------------------------------------------------------------------
-- 2) tasks：stop 请求 / 确认 / 失败三字段（不新增状态枚举）
-- ----------------------------------------------------------------------------
ALTER TABLE tasks
  ADD COLUMN stop_requested_at DATETIME     DEFAULT NULL COMMENT '用户发起停止请求的时间（进入 stop 即写）',
  ADD COLUMN stop_confirmed_at DATETIME     DEFAULT NULL COMMENT 'Python 确认停止的时间（仅成功确认后写，不伪造）',
  ADD COLUMN stop_error        VARCHAR(255) DEFAULT NULL COMMENT '停止失败原因（best-effort；成功时 NULL）';

-- ----------------------------------------------------------------------------
-- 3) llm_usage：run 归属 + prompt cache 计量（未知保持 NULL，不写 0）
-- ----------------------------------------------------------------------------
ALTER TABLE llm_usage
  ADD COLUMN run_id                     VARCHAR(36) DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id）；NULL=未知/系统级',
  ADD COLUMN cached_input_tokens        INT         DEFAULT NULL COMMENT '供应商 prompt cache 命中输入 token；NULL=未上报（不得写 0）',
  ADD COLUMN cache_creation_input_tokens INT        DEFAULT NULL COMMENT '供应商 prompt cache 写入输入 token；NULL=未上报',
  ADD COLUMN cache_report_status        VARCHAR(16) DEFAULT NULL COMMENT '缓存上报状态：reported/not_reported/unsupported；NULL=未知',
  ADD COLUMN tool_cache_hits            INT         DEFAULT NULL COMMENT '工具结果缓存命中次数（H4 启用）；NULL=未采集';

-- ----------------------------------------------------------------------------
-- 4) outputs：无需新增索引
--    outputs.task_id 已有外键 fk_outputs_task_id 的自动索引（首列 task_id），
--    Output API 的 `AND task_id = ?` 直接可用。执行 diag 第 3 段可核对现状。
-- ----------------------------------------------------------------------------