-- ============================================================================
-- 迁移脚本：2026-11-12 P5 运行时基础
--   （task_mandates / task_runs / task_events / callback_dedup + tasks 增列）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 依据：AGENT-EXECUTION-SPEC.md §4.1-4.5；
--       doc/架构决策记录.md D52(:515)、D57(:659-671)；
--       doc/电子规划/p5/T0-裁决记录.md T0-2b / T0-3a。
-- 闸门：
--   ① 遵守 D52「只增不改、向后兼容」：本脚本只新增 4 张表、tasks 4 列与 1 个唯一索引；
--      不删列、不改类型、不改既有字段/索引语义；新增列均可空或有默认值。
--   ② callback_dedup 的 claim 语义（V1 使用）：
--        INSERT INTO callback_dedup (op, request_id, task_id) VALUES (?, ?, ?);
--      插入成功 = 首次处理；捕获 DuplicateKeyException（MySQL ERROR 1062）= 重复回调，
--      直接返回，**不先查后写**。claim 与业务写入必须在同一事务内（由 Java 保证）。
--   ③ P1 全部用例必须仍通过（D52 / D57 前置条件）；本脚本不写业务数据。
--   ④ 本迁移**不含**存量任务补发 Mandate（tasks.mandate_id 保持 NULL）：
--      补发属 V3 动作⑥，由 V3 的独立迁移/脚本完成。
-- 注意：MySQL 8 不支持 ADD COLUMN IF NOT EXISTS —— tasks 增列部分**只能执行一次**；
--       4 张新表用 CREATE TABLE IF NOT EXISTS，可安全重复执行。
-- 回滚：
--   DROP TABLE IF EXISTS callback_dedup, task_events, task_runs, task_mandates;
--   ALTER TABLE tasks
--     DROP INDEX uk_tasks_idempotency,
--     DROP COLUMN current_run_id, DROP COLUMN mandate_id,
--     DROP COLUMN origin, DROP COLUMN idempotency_key;
-- 生成：2026-11-12（T0-B）
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1. task_mandates — 任务授权表（SPEC §4.1）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS task_mandates (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '授权ID，主键',
  task_id         BIGINT UNSIGNED NOT NULL COMMENT '任务ID，外键→tasks.id，一任务一授权',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '发起人用户ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID',
  strength        VARCHAR(16)     NOT NULL DEFAULT 'explicit' COMMENT '强度：explicit（用户直接发起）/inferred（定时或 Agent 转派）',
  origin          VARCHAR(32)     NOT NULL COMMENT '来源：user/voice/schedule/agent_message/retry',
  origin_ref      VARCHAR(128)    DEFAULT NULL COMMENT '来源引用：消息ID、定时任务ID、父任务ID',
  scope_json      JSON            NOT NULL COMMENT '授权范围：{"workspace_path":"...","allowed_tools":["file_read"],"write_outputs":true}',
  policy_version  VARCHAR(64)     NOT NULL COMMENT '签发时的策略版本（scope + 工具清单的哈希）',
  issued_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  revoked_at      DATETIME        DEFAULT NULL COMMENT '撤销时间；非空即失效',
  revoked_by      BIGINT UNSIGNED DEFAULT NULL COMMENT '撤销人用户ID',
  revoke_reason   VARCHAR(200)    DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_mandates_task (task_id),
  KEY idx_task_mandates_user (user_id, issued_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务授权表（不可变；撤销只写 revoked_at）';

-- ----------------------------------------------------------------------------
-- 2. task_runs — 任务执行实例表（SPEC §4.2）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS task_runs (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  run_id          CHAR(36)        NOT NULL COMMENT '运行ID（UUID），跨进程唯一',
  task_id         BIGINT UNSIGNED NOT NULL COMMENT '任务ID，外键→tasks.id',
  attempt_no      INT             NOT NULL COMMENT '第几次执行，从 1 开始',
  state           VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT 'pending/running/ended',
  started_at      DATETIME        DEFAULT NULL,
  ended_at        DATETIME        DEFAULT NULL,
  ended_reason    VARCHAR(32)     DEFAULT NULL COMMENT 'completed/error/cancelled/restarted/revoked',
  report_status   VARCHAR(20)     DEFAULT NULL COMMENT 'run 的最后一次报告状态',
  report_summary  TEXT            DEFAULT NULL,
  report_at       DATETIME        DEFAULT NULL,
  heartbeat_at    DATETIME        DEFAULT NULL COMMENT 'Python 心跳；超过 90 秒视为失联',
  host            VARCHAR(100)    DEFAULT NULL COMMENT '执行主机名',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_runs_run (run_id),
  UNIQUE KEY uk_task_runs_attempt (task_id, attempt_no),
  KEY idx_task_runs_state (state, heartbeat_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务执行实例表（运行态唯一真源）';

-- ----------------------------------------------------------------------------
-- 3. task_events — 任务审计事件表（SPEC §4.3）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS task_events (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id     BIGINT UNSIGNED NOT NULL,
  run_id      CHAR(36)        DEFAULT NULL,
  event_type  VARCHAR(32)     NOT NULL COMMENT 'created/dispatched/run_started/reported/run_ended/mandate_revoked/resumed',
  payload     JSON            DEFAULT NULL,
  actor       VARCHAR(32)     NOT NULL COMMENT 'user/system/python/agent',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_task_events_task (task_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务审计事件表（只追加，不修改）';

-- ----------------------------------------------------------------------------
-- 4. callback_dedup — 回调幂等表（SPEC §4.4）
--    claim 语义见文件头 ②：INSERT 成功即首次，1062 即重复。
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS callback_dedup (
  op          VARCHAR(32)  NOT NULL COMMENT '回调操作：task_status/task_step/conversation/...',
  request_id  CHAR(36)     NOT NULL COMMENT 'Python 生成的幂等键',
  task_id     BIGINT UNSIGNED DEFAULT NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (op, request_id),
  KEY idx_callback_dedup_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='回调幂等表（插入成功才处理业务）';

-- ----------------------------------------------------------------------------
-- 5. tasks 增列（SPEC §4.5 + T0-2b / D57）
--    idempotency_key：输入哈希，无时间片；列可空，存量 INSERT 不冲突。
-- ----------------------------------------------------------------------------
ALTER TABLE tasks
  ADD COLUMN idempotency_key VARCHAR(64) DEFAULT NULL COMMENT '创建幂等键（输入哈希，无时间片；ADR D57）' AFTER input_type,
  ADD COLUMN origin VARCHAR(32) NOT NULL DEFAULT 'user' COMMENT '来源：user/voice/schedule/agent_message/retry' AFTER idempotency_key,
  ADD COLUMN mandate_id BIGINT UNSIGNED DEFAULT NULL COMMENT '关联授权ID' AFTER origin,
  ADD COLUMN current_run_id CHAR(36) DEFAULT NULL COMMENT '当前运行ID' AFTER mandate_id,
  ADD UNIQUE KEY uk_tasks_idempotency (user_id, agent_id, idempotency_key);
