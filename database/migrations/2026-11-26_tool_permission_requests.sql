-- ============================================================================
-- V2-A1 · 审批请求状态表（tool_permission_requests）
-- ============================================================================
-- 日期   ：2026-11-26
-- 依据   ：doc/电子规划/ag/cards/V2-A1-APPROVAL-STATE.md §3（DB）
-- 范围（只增不改）：
--   1) 新增 1 张表，持久化「高风险工具审批请求 + 用户决定」，支撑：
--        - 按 (approval_task_id, request_id) 幂等（重复注册/重复回执只生效一次）；
--        - 浏览器刷新/WS 重连后 owner-only 补拉仍 pending 的请求；
--        - 审批与 tool/args_hash/policy_version/run_id 绑定，Python 回执时复核；
--   2) 不改既有表结构/索引/数据，不建物理外键（与 P5 各表同口径，一致性由 Java 保证）；
--   3) 写权归属：Java（task 包 ToolPermissionService / ToolPermissionRepository）；
--      Python 不直连本表，经 /api/v1/internal/tool-permissions 注册、/tasks/{id}/permission 回执。
-- 字段口径：
--   - request_id 由 Python 生成（12 hex），与 WS tool_permission_request 同源；
--   - approval_task_id 是审批面板/回执归属任务（团队/委派时是父任务），task_id 是实际执行任务；
--   - args_hash 为规范化 JSON（键排序/UTF-8/SHA-256）的 64 位小写十六进制；
--   - status：requested / submitting / approved / denied / failed / expired；
--   - expires_at 由 Java 按 Python 上报的 expires_in 生成，pending 查询按它判断过期。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控备份后统一执行一次；
--   - 重复执行会因表已存在报 1050（预期保护，不会产生半套结构）。
-- 回滚：见同目录 2026-11-26_tool_permission_requests_rollback.sql。
-- ============================================================================

CREATE TABLE tool_permission_requests (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  request_id       VARCHAR(64)     NOT NULL COMMENT '许可请求ID（Python 生成，WS 事件同源）',
  task_id          BIGINT UNSIGNED NOT NULL COMMENT '实际执行任务ID（团队/委派时为子任务）',
  approval_task_id BIGINT UNSIGNED NOT NULL COMMENT '审批面板/回执归属任务ID（通常为父任务或本任务）',
  user_id          BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID',
  agent_id         BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID',
  run_id           VARCHAR(36)     NOT NULL DEFAULT '' COMMENT '运行ID（task_runs.run_id）；空串仅为兼容占位，新注册必须非空',
  tool             VARCHAR(64)     NOT NULL COMMENT '工具编码（shell_exec/code_exec/mcp__*/kwey_write...）',
  risk             VARCHAR(16)     NOT NULL DEFAULT 'exec' COMMENT '风险级别：exec/write/external',
  args_json        TEXT            DEFAULT NULL COMMENT '工具入参快照（JSON 文本；断线补拉时展示命令原文）',
  args_hash        CHAR(64)        NOT NULL COMMENT '规范化参数 SHA-256（64 位小写十六进制）',
  policy_version   VARCHAR(64)     NOT NULL COMMENT '发起审批时的 Mandate 策略版本',
  status           VARCHAR(16)     NOT NULL DEFAULT 'requested' COMMENT 'requested/submitting/approved/denied/failed/expired',
  decision         VARCHAR(16)     DEFAULT NULL COMMENT '用户决定：allow_once/allow_task/deny',
  reason           VARCHAR(512)    DEFAULT NULL COMMENT '请求说明（给用户看的原因）',
  last_error       VARCHAR(256)    DEFAULT NULL COMMENT '最近一次转发失败原因（可重试；不改变决策语义）',
  workspace_path   VARCHAR(1024)   DEFAULT NULL COMMENT '当前工作区路径',
  step_order       INT             DEFAULT NULL COMMENT '对应任务步骤序号（可空）',
  tool_call_id     VARCHAR(64)     DEFAULT NULL COMMENT 'LLM tool_call_id（可空；仅用于前端工具卡映射）',
  expires_at       DATETIME        NOT NULL COMMENT '过期时间；pending 查询按此判断（过期视为 expired）',
  decided_by       BIGINT UNSIGNED DEFAULT NULL COMMENT '决定用户ID',
  decided_at       DATETIME        DEFAULT NULL COMMENT '决定时间',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_tool_permission_requests (approval_task_id, request_id),
  KEY idx_tool_permission_requests_pending (approval_task_id, status, expires_at),
  KEY idx_tool_permission_requests_task (task_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='高风险工具审批请求状态表（V2-A1；owner-only 持久化 + 幂等 + 参数绑定）';