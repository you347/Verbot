-- ============================================================================
-- 迁移脚本：M1 增量（多 Agent 最小闭环）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 内容：与 schema.sql「八、M1 增量」等价，但去掉 DROP、改 CREATE TABLE IF NOT EXISTS。
-- 注意：MySQL 8 不支持 ADD COLUMN IF NOT EXISTS —— 本脚本**只能执行一次**；
--       重复执行会在 ADD COLUMN / ADD CONSTRAINT 处报已存在，属预期。
-- 回滚：见文件末尾注释（M1 全部为新增，可直接 DROP 新表 + DROP COLUMN）。
-- 生成：2026-10-14
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 8.1 agent_configs 增列
ALTER TABLE agent_configs
  ADD COLUMN workspace_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（M1 单工作区，暂可空）',
  ADD COLUMN capability_contract JSON            DEFAULT NULL COMMENT '能力契约：输入/输出 JSON Schema',
  ADD COLUMN capability_tags     JSON            DEFAULT NULL COMMENT '能力标签数组（候选筛选）',
  ADD COLUMN info_types          JSON            DEFAULT NULL COMMENT '可提供的信息类型数组',
  ADD COLUMN comm_permissions    JSON            DEFAULT NULL COMMENT '通信权限策略';

-- 8.2 tasks 增列
ALTER TABLE tasks
  ADD COLUMN task_prompt TEXT DEFAULT NULL COMMENT '任务提示词（角色提示词见 agent_configs.system_prompt）';

-- 8.3 agent_messages
CREATE TABLE IF NOT EXISTS agent_messages (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '消息ID，主键',
  workspace_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID',
  sender_agent_id     BIGINT UNSIGNED NOT NULL COMMENT '发送方 Agent ID',
  recipient_agent_id  BIGINT UNSIGNED DEFAULT NULL COMMENT '接收方 Agent ID',
  message_type        VARCHAR(30)     NOT NULL COMMENT '消息类型',
  task_id             BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID',
  request_id          VARCHAR(64)     DEFAULT NULL COMMENT '关联请求ID',
  dedup_key           CHAR(64)        DEFAULT NULL COMMENT '去重键（SHA-256）',
  purpose             VARCHAR(200)    DEFAULT NULL COMMENT '请求目的',
  info_scope          JSON            DEFAULT NULL COMMENT '所需信息范围',
  body                JSON            DEFAULT NULL COMMENT '消息正文/结构化数据',
  status              VARCHAR(20)     NOT NULL DEFAULT 'pending' COMMENT '状态',
  priority            TINYINT         NOT NULL DEFAULT 0 COMMENT '优先级',
  token_budget        INT             DEFAULT NULL COMMENT '单次响应 Token 预算',
  created_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_messages_task_created (task_id, created_at),
  KEY idx_agent_messages_sender_created (sender_agent_id, created_at),
  KEY idx_agent_messages_recipient (recipient_agent_id),
  KEY idx_agent_messages_dedup_key (dedup_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent 间通信审计表（M1）';

-- 8.4 work_reports
CREATE TABLE IF NOT EXISTS work_reports (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '报告ID，主键',
  workspace_id    BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '提交报告的 Agent ID',
  task_id         BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID',
  status          VARCHAR(20)     NOT NULL COMMENT '任务状态',
  summary         TEXT            DEFAULT NULL COMMENT '工作摘要',
  deliverables    JSON            DEFAULT NULL COMMENT '交付物列表',
  conclusions     JSON            DEFAULT NULL COMMENT '关键结论（含来源）',
  evidence        JSON            DEFAULT NULL COMMENT '证据/来源',
  open_issues     JSON            DEFAULT NULL COMMENT '未解决问题',
  blockers        TEXT            DEFAULT NULL COMMENT '阻塞原因',
  follow_ups      TEXT            DEFAULT NULL COMMENT '后续建议',
  info_updated_at DATETIME        DEFAULT NULL COMMENT '信息更新时间',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_work_reports_task (task_id),
  KEY idx_work_reports_agent_created (agent_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='结构化工作报告表（M1）';

-- 8.5 llm_usage
CREATE TABLE IF NOT EXISTS llm_usage (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '统计ID，主键',
  workspace_id  BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID',
  user_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联用户ID',
  agent_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '关联 Agent ID',
  task_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID',
  model_name    VARCHAR(50)     NOT NULL COMMENT '模型名',
  input_tokens  INT             DEFAULT NULL COMMENT '输入 Token',
  output_tokens INT             DEFAULT NULL COMMENT '输出 Token',
  llm_calls     INT             NOT NULL DEFAULT 0 COMMENT 'LLM 调用次数',
  comm_requests INT             NOT NULL DEFAULT 0 COMMENT '通信请求次数',
  cache_hits    INT             NOT NULL DEFAULT 0 COMMENT '缓存命中次数',
  wait_ms       INT             DEFAULT NULL COMMENT '请求等待时间（毫秒）',
  duration_ms   INT             DEFAULT NULL COMMENT '耗时（毫秒）',
  success       TINYINT         NOT NULL DEFAULT 1 COMMENT '是否成功',
  fail_reason   VARCHAR(200)    DEFAULT NULL COMMENT '失败原因',
  is_estimated  TINYINT         NOT NULL DEFAULT 0 COMMENT '1=估算值（非实测）',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_llm_usage_task (task_id),
  KEY idx_llm_usage_agent_created (agent_id, created_at),
  KEY idx_llm_usage_user_created (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='LLM/通信/缓存成本统计表（M1）';

-- 8.6 记忆增列
ALTER TABLE global_memories
  ADD COLUMN workspace_id BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID',
  ADD COLUMN version      INT             NOT NULL DEFAULT 1 COMMENT '版本号（乐观并发）',
  ADD COLUMN confidence   VARCHAR(16)     DEFAULT NULL COMMENT '可信度',
  ADD COLUMN verified     TINYINT         NOT NULL DEFAULT 0 COMMENT '是否已验证',
  ADD COLUMN valid_until  DATETIME        DEFAULT NULL COMMENT '失效时间',
  ADD COLUMN acl          JSON            DEFAULT NULL COMMENT '条目+字段级可见范围';

ALTER TABLE agent_memories
  ADD COLUMN workspace_id BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID',
  ADD COLUMN version      INT             NOT NULL DEFAULT 1 COMMENT '版本号（乐观并发）',
  ADD COLUMN confidence   VARCHAR(16)     DEFAULT NULL COMMENT '可信度',
  ADD COLUMN verified     TINYINT         NOT NULL DEFAULT 0 COMMENT '是否已验证',
  ADD COLUMN valid_until  DATETIME        DEFAULT NULL COMMENT '失效时间',
  ADD COLUMN acl          JSON            DEFAULT NULL COMMENT '条目+字段级可见范围';

-- 8.7 M1 新表外键
ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_sender_agent_id FOREIGN KEY (sender_agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;
ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_recipient_agent_id FOREIGN KEY (recipient_agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;
ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE work_reports
  ADD CONSTRAINT fk_work_reports_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;
ALTER TABLE work_reports
  ADD CONSTRAINT fk_work_reports_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL;
ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;
ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

-- ============================================================================
-- 回滚（如需）：M1 全部为新增，可直接执行以下语句恢复 P1 结构
-- ----------------------------------------------------------------------------
-- DROP TABLE IF EXISTS agent_messages;
-- DROP TABLE IF EXISTS work_reports;
-- DROP TABLE IF EXISTS llm_usage;
-- ALTER TABLE agent_configs DROP COLUMN workspace_id, DROP COLUMN capability_contract,
--   DROP COLUMN capability_tags, DROP COLUMN info_types, DROP COLUMN comm_permissions;
-- ALTER TABLE tasks DROP COLUMN task_prompt;
-- ALTER TABLE global_memories DROP COLUMN workspace_id, DROP COLUMN version,
--   DROP COLUMN confidence, DROP COLUMN verified, DROP COLUMN valid_until, DROP COLUMN acl;
-- ALTER TABLE agent_memories DROP COLUMN workspace_id, DROP COLUMN version,
--   DROP COLUMN confidence, DROP COLUMN verified, DROP COLUMN valid_until, DROP COLUMN acl;
-- ============================================================================