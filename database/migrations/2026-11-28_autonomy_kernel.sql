-- ============================================================================
-- K-C · Autonomy Kernel 契约表（agent_goals / agent_inbox / agent_policies / agent_outbox）
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/K-C-AUTONOMY-CONTRACT.md；
--          doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md §2（K-C 冻结）、§3、§4；
--          doc/autoagent.md §4.2（Autonomy Kernel）、§5.1（建议新增对象）、§6（关键技术流程）
-- 范围（additive，只增不改）：
--   1) 新建四张表，作为 Autonomy Kernel 的持久化真源：
--      agent_goals（持久目标）、agent_inbox（待评估事件/提案）、agent_policies（用户/目标策略）、
--      agent_outbox（可靠投递/主动消息）；
--   2) 索引按规划 §2：
--      agent_goals：PRIMARY(id)、(user_id, status)、(status, next_action_at)；
--      agent_inbox：PRIMARY(id)、UNIQUE(dedupe_key)、(status, available_at)、
--        (user_id, event_type)、(goal_id)；
--      agent_policies：PRIMARY(id)、UNIQUE(user_id, scope_type, scope_id)；
--      agent_outbox：PRIMARY(id)、UNIQUE(dedupe_key)、(status, next_attempt_at)、
--        (user_id, created_at)；
--   3) 不建物理外键（与 tasks/task_runs/harness_jobs 现有风格一致：归属只做逻辑校验）。
-- 字段语义要点：
--   - agent_goals.status：active/paused/achieved/abandoned；version 供 Java 乐观锁；
--       next_action_at 是调度器扫描依据；expires_at 到期后不再触发自主执行；
--       current_task_id 只存当前关联 task（逻辑关联 tasks.id，可空）；
--       budget_json 为目标级预算快照（token/费用/时长/工具次数/并发，K-S 解释）；
--   - agent_inbox.event_type/source/source_id：
--       dedupe_key = sha256(event_type|source|source_id|user_id)，CHAR(64) 唯一；
--       重复写入返回已有行（服务层实现，不依赖 upsert 覆盖首写字段）；
--       source_id 缺省空串而非 NULL：保证去重键稳定（NULL 参与拼接会漂移）；
--       status：pending/processing/done/dropped/failed；
--       available_at 是调度器到期扫描依据；claimed_by/lease_until/attempts/last_error
--       是内部租约字段，公共 DTO 不暴露；
--       **提案不使用独立表**：event_type='proposal'，payload_json 含
--       goal_id/task_id/plan_hash/risk/summary；同一 goal 的 pending 提案最多 1 条
--       由服务层事务校验（DB 不建部分唯一索引，避免与普通事件冲突）；
--   - agent_policies.scope_type：user/goal/agent；scope_id 为 NULL 表示 user 作用域
--       （MySQL 唯一索引不判 NULL，因此 user 作用域单行由服务层事务保证，见报告未决）；
--       allowed_tools_json/budget_json/dnd_json 存策略 JSON；enabled=0 表示自主能力暂停，
--       不停止用户任务；version 供乐观锁；
--   - agent_outbox.channel：daymind/ws/tauri/inbox；priority：high/normal/low；
--       status：pending/sent/failed/dead；dedupe_key CHAR(64) 唯一，重复入队返回已有行；
--       next_attempt_at 是投递器到期扫描依据；attempts/last_error 记录重试；
--       超过 max-attempts 置 dead（死信，人工处理）；正文 body 只留在本表，不入事件。
-- 明确不做：
--   - 不建 agent_proposals（提案走 agent_inbox.event_type='proposal'）；
--   - 不建 agent_memory_index/tool_ledger/job_output_chunks 等其它对象；
--   - 不改 tasks/task_runs/task_events/user_settings 等既有表与事件语义；
--   - 不建物理外键、不写业务种子数据、不做调度/投递实现（K-J1/J2/K-S）。
-- 幂等：
--   - CREATE TABLE IF NOT EXISTS + 索引内联在建表语句中：重复执行不报错、不产生半套结构；
--   - 新表 additive，不触碰既有行。
-- 执行纪律：
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 执行前无需备份（只新增表）；执行后可用下方「校验」段核对；
--   - 回滚：见同目录 2026-11-28_autonomy_kernel_rollback.sql（仅删本迁移四表，人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) agent_goals：持久目标（跨多个 task_run 存活）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_goals (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '目标ID，主键',
  user_id           BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（JWT 解析；逻辑关联 users.id）',
  agent_id          BIGINT UNSIGNED DEFAULT NULL COMMENT '执行 Agent ID（可空；逻辑关联 agent_configs.id）',
  title             VARCHAR(255)    NOT NULL COMMENT '目标标题',
  objective         TEXT            DEFAULT NULL COMMENT '目标描述（给模型/用户看的意图）',
  success_criteria  TEXT            DEFAULT NULL COMMENT '成功标准（可验证；K-G 验证依据）',
  status            VARCHAR(16)     NOT NULL DEFAULT 'active' COMMENT 'active/paused/achieved/abandoned',
  priority          INT             NOT NULL DEFAULT 50 COMMENT '优先级（数值越大越优先；默认 50）',
  autonomy_level    VARCHAR(16)     NOT NULL DEFAULT 'L2' COMMENT '自主等级（L1/L2/L3；默认 L2）',
  budget_json       JSON            DEFAULT NULL COMMENT '目标预算快照（token/费用/时长/工具次数/并发）',
  next_action_at    DATETIME(3)     DEFAULT NULL COMMENT '下一次可自主推进时间（调度器扫描依据）',
  expires_at        DATETIME(3)     DEFAULT NULL COMMENT '目标过期时间（到期不再自主执行）',
  current_task_id   BIGINT UNSIGNED DEFAULT NULL COMMENT '当前关联任务ID（逻辑关联 tasks.id；可空）',
  version           INT             NOT NULL DEFAULT 1 COMMENT '版本号（Java 乐观锁；每次更新 +1）',
  created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_goals_user_status (user_id, status),
  KEY idx_agent_goals_status_next (status, next_action_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：持久目标（K-C；Java 单写，跨 task_run 存活）';

-- ----------------------------------------------------------------------------
-- 2) agent_inbox：待评估事件 / 提案（去重 + 租约 + 背压）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_inbox (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '收件箱行ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（去重键输入；逻辑关联 users.id）',
  goal_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联目标ID（逻辑关联 agent_goals.id；可空）',
  event_type    VARCHAR(64)     NOT NULL COMMENT '事件类型（含 proposal；canonical 事件名同口径）',
  source        VARCHAR(64)     NOT NULL COMMENT '来源（scheduler/task/daymind/memory/user/system 等）',
  source_id     VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '来源内唯一ID（参与 dedupe；空串而非 NULL）',
  payload_json  JSON            DEFAULT NULL COMMENT '事件载荷（提案含 goal_id/task_id/plan_hash/risk/summary）',
  dedupe_key    CHAR(64)        NOT NULL COMMENT '去重键：sha256(event_type|source|source_id|user_id)',
  status        VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT 'pending/processing/done/dropped/failed',
  available_at  DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '可被调度/领取的时间',
  claimed_by    VARCHAR(64)     DEFAULT NULL COMMENT '当前租约持有者（内部字段；公共 DTO 不暴露）',
  lease_until   DATETIME(3)     DEFAULT NULL COMMENT '租约到期时间（内部字段；过期可被重新领取）',
  attempts      INT             NOT NULL DEFAULT 0 COMMENT '领取/处理尝试次数',
  last_error    VARCHAR(512)    DEFAULT NULL COMMENT '最近一次失败摘要（≤512 字符；禁止正文）',
  created_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  processed_at  DATETIME(3)     DEFAULT NULL COMMENT '进入终态（done/dropped/failed）的时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_inbox_dedupe_key (dedupe_key),
  KEY idx_agent_inbox_status_available (status, available_at),
  KEY idx_agent_inbox_user_event_type (user_id, event_type),
  KEY idx_agent_inbox_goal (goal_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：待评估事件/提案（K-C；dedupe_key 唯一，提案走 event_type=proposal）';

-- ----------------------------------------------------------------------------
-- 3) agent_policies：用户 / 目标 / Agent 自主策略（等级、工具、预算、免打扰）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_policies (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '策略ID，主键',
  user_id            BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  scope_type         VARCHAR(16)     NOT NULL COMMENT '作用域：user/goal/agent',
  scope_id           BIGINT UNSIGNED DEFAULT NULL COMMENT '作用域ID（user 作用域为 NULL；goal/agent 为目标/Agent ID）',
  autonomy_level     VARCHAR(16)     NOT NULL DEFAULT 'L2' COMMENT '自主等级（L1/L2/L3；默认 L2）',
  allowed_tools_json JSON            DEFAULT NULL COMMENT '允许工具范围（JSON；NULL=按默认策略）',
  budget_json        JSON            DEFAULT NULL COMMENT '预算策略（JSON；token/费用/时长/工具次数/并发）',
  dnd_json           JSON            DEFAULT NULL COMMENT '免打扰策略（JSON；默认 22:00–08:00）',
  enabled            TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '自主能力开关：1=启用 0=暂停（不停止用户任务）',
  version            INT             NOT NULL DEFAULT 1 COMMENT '版本号（Java 乐观锁；每次更新 +1）',
  created_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_policies_scope (user_id, scope_type, scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：自主策略（K-C；user/goal/agent 作用域，DND/预算/工具白名单）';

-- ----------------------------------------------------------------------------
-- 4) agent_outbox：可靠投递 / 主动消息（去重 + 重试 + 死信）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_outbox (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '投递消息ID，主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  channel         VARCHAR(16)     NOT NULL COMMENT '渠道：daymind/ws/tauri/inbox',
  priority        VARCHAR(8)      NOT NULL DEFAULT 'normal' COMMENT '优先级：high/normal/low',
  title           VARCHAR(255)    NOT NULL COMMENT '消息标题',
  body            TEXT            DEFAULT NULL COMMENT '消息正文（只留本表；不入事件/日志）',
  dedupe_key      CHAR(64)        NOT NULL COMMENT '去重/合并键（生产者定义；CHAR(64) 十六进制）',
  status          VARCHAR(12)     NOT NULL DEFAULT 'pending' COMMENT 'pending/sent/failed/dead',
  next_attempt_at DATETIME(3)     DEFAULT NULL COMMENT '下一次投递尝试时间（投递器扫描依据）',
  expires_at      DATETIME(3)     DEFAULT NULL COMMENT '过期时间（过期不再投递）',
  related_task_id BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID（逻辑关联 tasks.id；可空）',
  attempts        INT             NOT NULL DEFAULT 0 COMMENT '投递尝试次数（超过上限置 dead）',
  last_error      VARCHAR(512)    DEFAULT NULL COMMENT '最近一次投递失败摘要（≤512 字符）',
  sent_at         DATETIME(3)     DEFAULT NULL COMMENT '发送成功时间（status=sent 时写）',
  created_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_outbox_dedupe_key (dedupe_key),
  KEY idx_agent_outbox_status_next (status, next_attempt_at),
  KEY idx_agent_outbox_user_created (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：可靠投递/主动消息 Outbox（K-C；去重/重试/死信，正文只留本表）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表与索引：
-- SHOW CREATE TABLE agent_goals\G
-- SHOW CREATE TABLE agent_inbox\G
-- SHOW CREATE TABLE agent_policies\G
-- SHOW CREATE TABLE agent_outbox\G
-- 2) 索引齐备（agent_goals 应 3 行；agent_inbox 应 5 行；agent_policies 应 2 行；
--    agent_outbox 应 4 行）：
-- SELECT table_name, index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index)
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE()
--    AND table_name IN ('agent_goals','agent_inbox','agent_policies','agent_outbox')
--  GROUP BY table_name, index_name ORDER BY table_name, index_name;
-- 3) 明确不存在提案表：
-- SELECT COUNT(*) FROM information_schema.tables
--  WHERE table_schema = DATABASE() AND table_name = 'agent_proposals';  -- 应为 0
-- 4) 幂等复核：整段脚本再执行一次不报错，表结构不变。