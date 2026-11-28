-- ============================================================================
-- R-03P · 审批拒绝原因码（tool_permission_requests.reason_code）
-- ============================================================================
-- 日期   ：2026-11-27
-- 依据   ：doc/电子规划/ag/cards/R-03-SECURE-DEFAULTS.md §3.3；
--          doc/audit_2026-11-27/10-remediation-upgrade-plan.md W2 第 3 条（A5-02）
-- 范围（只增不改）：
--   1) tool_permission_requests 增加 reason_code VARCHAR(32) NULL，位置在 reason 之后；
--      语义 = 审批被拒绝/结束的稳定原因码（不是给用户看的自由文本）：
--        user        用户主动拒绝（decision=deny 回执）
--        timeout     等待超时（Java 到期收敛 / Python 超时后 404）
--        no_approver 无审批人（headless 子 run 等）
--        unavailable 审批通道不可用（注册/转发失败等）
--        policy      策略拒绝（policy ask/deny 路径）
--        no_context  无任务上下文（fail-closed deny）
--      旧行一律 NULL（迁移不回填、不猜测历史原因）；approved 行保持 NULL。
--   2) 不改 status/decision 枚举（requested/submitting/approved/denied/failed/expired
--      与 allow_once/allow_task/deny 均不变），避免扩状态机。
--   3) 不新增索引：reason_code 只用于读取展示/审计，不参与查询过滤。
-- 明确不做：
--   - 不回填历史行、不改列类型/可空性/默认值、不重命名既有列；
--   - 不把 reason（自由文本）与 reason_code（稳定枚举）混用。
-- 写权归属：Java（task 包 ToolPermissionService / ToolPermissionRepository）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控备份后统一执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行会报 1060（预期保护，
--     不会产生半套结构）；
--   - 建议执行前记录基线：SELECT COUNT(*) FROM tool_permission_requests;
-- 回滚：见同目录 2026-11-27_tool_permission_reason_rollback.sql。
-- ============================================================================

ALTER TABLE tool_permission_requests
  ADD COLUMN reason_code VARCHAR(32) DEFAULT NULL
    COMMENT '拒绝/结束原因码：user/timeout/no_approver/unavailable/policy/no_context；NULL=历史行或批准'
    AFTER reason;