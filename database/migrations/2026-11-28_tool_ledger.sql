-- ============================================================================
-- C3-C · 工具执行账本（tool_executions / tool_execution_attempts）
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/C3-C-LEDGER-CONTRACT.md；
--          doc/电子规划/ag/design/R-Batch3C-规划.md §2（C1-C4）、§4；
--          doc/电子规划/ag/design/Agent-Harness-执行面设计.md §7.1-§7.2、§11.2-§11.3
-- 范围（additive，只增不改）：
--   1) 新建 tool_executions（一次逻辑工具调用）与 tool_execution_attempts（每次实际执行）
--      两张表，作为工具执行账本的唯一持久化真源；Java 单写，Python 只经内部 API 读写；
--   2) 索引按卡：
--      tool_executions：PRIMARY(execution_id)、UNIQUE(idempotency_key)、
--        (task_id, created_at)、(run_id, step_order)、(state, updated_at)；
--      tool_execution_attempts：PRIMARY(attempt_id)、UNIQUE(execution_id, attempt_no)；
--   3) 不建物理外键（与 tasks/task_runs/harness_jobs 现有风格一致：归属只做逻辑校验）。
-- 字段语义要点：
--   - execution_id / attempt_id VARCHAR(36) 主键（Java 生成 UUID，Python 只读）；
--   - idempotency_key CHAR(64) 唯一 =
--       sha256(task_id|run_id|step_order|tool_call_id|tool|canonical_args_hash)，
--       保证「同一次逻辑调用只落一行」（C3）；不含 user_id，归属由 Java 从 tasks 行解析；
--   - args_hash CHAR(64) / args_preview VARCHAR(512)：完整参数**不落 Java**（C4/A7），
--       只存规范化 hash 与脱敏短预览；正文留在 LangGraph checkpoint / tool_result_events；
--   - retry_mode / max_attempts：创建时的重试策略快照（never/transient/idempotent；
--       设计 §7.5 最多 3 次 attempt）；账本只记录，不改变工具行为（C1）；
--   - state：pending/running/succeeded/failed/unknown/retry_wait（设计 §7.2）；
--       迁移：pending → running → succeeded/failed/unknown；failed → retry_wait → running；
--       succeeded/unknown 为不可逆终态；unknown 禁止自动重跑（C6），交人工确认；
--   - attempt_count：已创建的 attempt 数；以 tool_execution_attempts 唯一键为准，
--       不采信客户端上报的更小值；
--   - result_ref：Job 或 tool_result_event 的不透明引用（VARCHAR(255)），不存正文；
--   - error_class：RetryableTransient/NonRetryable/OutcomeUnknown/SideEffectCommitted
--       （设计 §7.4）；error_code VARCHAR(64) / error_message VARCHAR(512) 只存脱敏短摘要；
--   - attempt.state：running/succeeded/failed/unknown（attempt 不承载 retry_wait）；
--   - worker_id / fencing_token：执行者与 fencing 快照（设计 §6.4）；旧 attempt 迟到
--       回写不得覆盖新 attempt（Java 条件更新，库层只提供唯一键）；
--   - 时间列统一 DATETIME(3)（毫秒），与 harness_jobs 口径一致。
-- 明确不做：
--   - 不改 tasks/task_runs/tool_result_events/harness_jobs 等任何既有表与事件语义；
--   - 不建物理外键、不写业务数据、不建 task_run_recoveries（H3）、不做自动恢复；
--   - 不存工具参数/命令/结果正文；不建第二套 Job/消息队列。
-- 幂等：
--   - CREATE TABLE IF NOT EXISTS + 索引内联在建表语句中：重复执行不报错、不产生半套结构；
--   - 新表 additive，不触碰既有行。
-- 执行纪律：
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 执行前无需备份（只新增表）；执行后可用下方「校验」段核对；
--   - 回滚：见同目录 2026-11-28_tool_ledger_rollback.sql（仅删本迁移两表，人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) tool_executions：一次逻辑工具调用
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tool_executions (
  execution_id  VARCHAR(36)  NOT NULL COMMENT '逻辑执行ID（Java 生成 UUID，跨进程唯一）',
  idempotency_key CHAR(64)   NOT NULL COMMENT '幂等键：sha256(task_id|run_id|step_order|tool_call_id|tool|args_hash)',
  task_id       BIGINT       NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  run_id        VARCHAR(64)  DEFAULT NULL COMMENT '来源运行ID（task_runs.run_id；可空）',
  step_order    INT          NOT NULL COMMENT 'ReAct 步骤序号（与 task_steps.step_order 同口径）',
  tool_call_id  VARCHAR(64)  NOT NULL COMMENT 'LLM tool_calls 调用ID（与 step_order 共同定位一次调用）',
  tool          VARCHAR(64)  NOT NULL COMMENT '工具编码（file_read/shell_exec/...）',
  args_hash     CHAR(64)     NOT NULL COMMENT '规范化参数 SHA-256（参数原文不落 Java）',
  args_preview  VARCHAR(512) NOT NULL DEFAULT '' COMMENT '参数短预览（≤512 字符；不含密钥/正文）',
  retry_mode    VARCHAR(16)  NOT NULL DEFAULT 'never' COMMENT '重试策略快照：never/transient/idempotent',
  max_attempts  INT          NOT NULL DEFAULT 1 COMMENT '最大 attempt 数（策略快照；设计 §7.5 上限 3）',
  state         VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/running/succeeded/failed/unknown/retry_wait',
  attempt_count INT          NOT NULL DEFAULT 0 COMMENT '已创建 attempt 数（以 attempts 唯一键为准）',
  result_ref    VARCHAR(255) DEFAULT NULL COMMENT '结果引用（Job ID 或 tool_result_event 引用；不存正文）',
  error_class   VARCHAR(32)  DEFAULT NULL COMMENT 'RetryableTransient/NonRetryable/OutcomeUnknown/SideEffectCommitted',
  error_code    VARCHAR(64)  DEFAULT NULL COMMENT '错误码（短枚举；便于检索）',
  error_message VARCHAR(512) DEFAULT NULL COMMENT '错误摘要（≤512 字符；禁止正文/宿主路径）',
  created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近状态变更时间',
  finished_at   DATETIME(3)  DEFAULT NULL COMMENT '进入终态的时间（unknown 也写；retry_wait 不写）',
  PRIMARY KEY (execution_id),
  UNIQUE KEY uk_tool_executions_idempotency_key (idempotency_key),
  KEY idx_tool_executions_task_created (task_id, created_at),
  KEY idx_tool_executions_run_step (run_id, step_order),
  KEY idx_tool_executions_state_updated (state, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='工具执行账本：一次逻辑工具调用（C3-C；Java 单写，参数只存 hash/preview）';

-- ----------------------------------------------------------------------------
-- 2) tool_execution_attempts：每次实际执行
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tool_execution_attempts (
  attempt_id    VARCHAR(36)  NOT NULL COMMENT '尝试ID（Java 生成 UUID）',
  execution_id  VARCHAR(36)  NOT NULL COMMENT '所属逻辑执行ID（tool_executions.execution_id；逻辑关联，无物理外键）',
  attempt_no    INT          NOT NULL COMMENT '第几次尝试（从 1 起，(execution_id, attempt_no) 唯一）',
  state         VARCHAR(16)  NOT NULL DEFAULT 'running' COMMENT 'running/succeeded/failed/unknown（attempt 不承载 retry_wait）',
  worker_id     VARCHAR(64)  DEFAULT NULL COMMENT '执行者ID（进程内唯一）',
  fencing_token CHAR(64)     DEFAULT NULL COMMENT 'fencing 令牌快照（旧 attempt 迟到写入由 Java 拒绝）',
  started_at    DATETIME(3)  DEFAULT NULL COMMENT '本次尝试开始时间',
  finished_at   DATETIME(3)  DEFAULT NULL COMMENT '本次尝试结束时间',
  duration_ms   INT          DEFAULT NULL COMMENT '耗时毫秒（Java 依据时间列计算，不采信客户端）',
  error_class   VARCHAR(32)  DEFAULT NULL COMMENT '错误分类（与 tool_executions.error_class 同口径）',
  result_ref    VARCHAR(255) DEFAULT NULL COMMENT '结果引用（Job ID 或 tool_result_event 引用；不存正文）',
  PRIMARY KEY (attempt_id),
  UNIQUE KEY uk_tool_execution_attempts_no (execution_id, attempt_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='工具执行账本：每次实际尝试（C3-C；旧 attempt 不得覆盖新 attempt）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表与索引：
-- SHOW CREATE TABLE tool_executions\G
-- SHOW CREATE TABLE tool_execution_attempts\G
-- 2) tool_executions 五组索引齐备（应返回 5 行：PRIMARY + 4 个二级/唯一索引）：
-- SELECT DISTINCT index_name FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'tool_executions';
-- 3) tool_execution_attempts 索引齐备（应返回 2 行：PRIMARY + 唯一键）：
-- SELECT DISTINCT index_name FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'tool_execution_attempts';
-- 4) 幂等复核：整段脚本再执行一次不报错，表结构不变。