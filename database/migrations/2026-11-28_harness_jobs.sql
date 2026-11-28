-- ============================================================================
-- H3A-J · Harness Job 控制面（harness_jobs）
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/H3A-J-JAVA-JOBS.md §1；
--          doc/电子规划/ag/design/R-Batch3A-规划.md §3.1（表/索引/状态）、§3.7（spool 布局）
-- 范围（additive，只增不改）：
--   1) 新建 harness_jobs 一张表，作为后台 Job（shell_exec/code_exec background=true）的
--      唯一持久化真源：queued → running → 终态，claim/fencing/租约/配额/输出游标都以此为凭据；
--   2) 索引四组：PRIMARY(job_id)、UNIQUE(idempotency_key)、
--      (task_id, created_at)、 (state, lease_expires_at)、(user_id, state)；
--   3) 不建物理外键（与 tasks/task_runs/task_events 现有风格一致：归属只做逻辑校验）。
-- 字段语义要点：
--   - job_id        VARCHAR(36) 主键（Java 生成 UUID，Python 只读）；
--   - idempotency_key CHAR(64) 幂等键 = sha256(user_id|task_id|run_id|tool_call_id|tool|args_hash)，
--                  唯一约束保证「同一逻辑提交只落一行」；
--   - args_hash CHAR(64) / args_preview VARCHAR(512)：后台参数**不落 Java**（A7），
--                  只存哈希与短预览，故 3A 不提供公共 retry；
--   - state         见 R-Batch3A-规划 §3.1：queued/running/cancel_requested/succeeded/
--                  failed/timed_out/cancelled/cancel_failed/unknown；
--                  终态 = succeeded/failed/timed_out/cancelled/cancel_failed；
--                  unknown 非终态但**禁止自动重跑**（A6，交人工/3B 对账）；
--   - worker_id / fencing_token / lease_expires_at：claim 时写入，租约清扫置 unknown 时清空；
--                  旧 token 写入一律 409（fencing 条件更新）；
--   - stdout_bytes/stderr_bytes/truncated：Python 心跳/结果上报的累计值，Java 只存不推算；
--   - spool_ref     VARCHAR(255)：spool 相对引用（{user_id}/{task_id}/{job_id}），
--                  公共输出 API 仍按 user_id/task_id/job_id/stream 构造真实路径，**不信任本列作任意路径**；
--                  终态且本列为空 = 输出不可用（410 OUTPUT_EXPIRED）；
--   - output_retention_until：结果落库时写 now + retention-hours；3A 不清理 spool（3B 定时清理）。
-- 明确不做：
--   - 不改 tasks/task_runs/task_events 的任何列与语义；不建外键；不写业务数据；
--   - 不建 tool_executions / task_run_recoveries（H2/H3）；
--   - 不建 spool 清理任务（3B）。
-- 幂等：
--   - CREATE TABLE IF NOT EXISTS + 索引内联在建表语句中：重复执行不报错、不产生半套结构；
--   - 新表 additive，不触碰既有行。
-- 执行纪律：
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 执行前无需备份（只新增表）；执行后可用下方「校验」段核对；
--   - 回滚：见同目录 2026-11-28_harness_jobs_rollback.sql（仅删本表，人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS harness_jobs (
  job_id                 VARCHAR(36)  NOT NULL COMMENT 'Job ID（Java 生成 UUID，跨进程唯一）',
  idempotency_key        CHAR(64)     NOT NULL COMMENT '幂等键：sha256(user_id|task_id|run_id|tool_call_id|tool|args_hash)',
  task_id                BIGINT       NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  run_id                 VARCHAR(64)  DEFAULT NULL COMMENT '来源运行ID（task_runs.run_id；可空）',
  agent_id               BIGINT       DEFAULT NULL COMMENT '执行 Agent ID（从 tasks 行解析，不信任调用方）',
  user_id                BIGINT       NOT NULL COMMENT '归属用户ID（从 tasks 行解析，公共 API 据此隔离）',
  tool                   VARCHAR(64)  NOT NULL COMMENT '工具编码（shell_exec/code_exec）',
  args_hash              CHAR(64)     NOT NULL COMMENT '规范化参数 SHA-256（命令原文不落 Java）',
  args_preview           VARCHAR(512) NOT NULL DEFAULT '' COMMENT '参数短预览（≤512 字符；不含密钥/正文）',
  state                  VARCHAR(24)  NOT NULL COMMENT 'queued/running/cancel_requested/succeeded/failed/timed_out/cancelled/cancel_failed/unknown',
  attempt_no             INT          NOT NULL DEFAULT 0 COMMENT 'claim 次数（0=未被执行者领取）',
  timeout_seconds        INT          NOT NULL DEFAULT 900 COMMENT '后台超时秒数（创建时钳制 [1, max-timeout]）',
  container_name         VARCHAR(128) DEFAULT NULL COMMENT '执行容器名（心跳上报；3B 孤儿对账用）',
  worker_id              VARCHAR(64)  DEFAULT NULL COMMENT '最近 claim 的执行者ID；租约清扫置 NULL',
  fencing_token          CHAR(64)     DEFAULT NULL COMMENT 'fencing 令牌（claim 生成；旧令牌写入 409）；租约清扫置 NULL',
  lease_expires_at       DATETIME(3)  DEFAULT NULL COMMENT '租约到期时间（心跳续约；过期由 Java 清扫器置 unknown）',
  exit_code              INT          DEFAULT NULL COMMENT '进程退出码（结果上报；NULL=未结束/未知）',
  timed_out              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否超时被 kill（1=是）',
  cancelled              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否被取消（1=是）',
  truncated              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '输出是否因配额被截断（1=是）',
  stdout_bytes           BIGINT       NOT NULL DEFAULT 0 COMMENT 'stdout 累计字节数（Python 上报）',
  stderr_bytes           BIGINT       NOT NULL DEFAULT 0 COMMENT 'stderr 累计字节数（Python 上报）',
  spool_ref              VARCHAR(255) NOT NULL DEFAULT '' COMMENT 'spool 相对引用（{user_id}/{task_id}/{job_id}）；空=无输出',
  error_code             VARCHAR(64)  DEFAULT NULL COMMENT '错误码（如 exec_failed/timeout/kill_failed；短枚举）',
  error_message          VARCHAR(512) DEFAULT NULL COMMENT '错误摘要（≤512 字符；禁止正文/宿主路径）',
  cancel_requested_at    DATETIME(3)  DEFAULT NULL COMMENT '用户/任务 stop 发起取消的时间（confirmed 之前）',
  created_at             DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  started_at             DATETIME(3)  DEFAULT NULL COMMENT '首次 claim 开始时间',
  finished_at            DATETIME(3)  DEFAULT NULL COMMENT '进入终态的时间（unknown 不写）',
  output_retention_until DATETIME(3)  DEFAULT NULL COMMENT '输出保留截止（结果落库时写；3B 清理依据）',
  PRIMARY KEY (job_id),
  UNIQUE KEY uk_harness_jobs_idempotency_key (idempotency_key),
  KEY idx_harness_jobs_task_created (task_id, created_at),
  KEY idx_harness_jobs_state_lease (state, lease_expires_at),
  KEY idx_harness_jobs_user_state (user_id, state)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Harness 后台 Job 控制面（H3A-J；claim/fencing/租约/配额/输出游标）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表与索引：
-- SHOW CREATE TABLE harness_jobs\G
-- 2) 四组索引齐备（应返回 5 行：PRIMARY + 4 个二级/唯一索引）：
-- SELECT DISTINCT index_name FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'harness_jobs';
-- 3) 幂等复核：整段脚本再执行一次不报错，表结构不变。