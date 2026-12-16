-- 2026-12-16_session_context_summaries.sql
-- 会话上下文摘要：用户手动「压缩当前对话」或后续自动压缩后的持久化产物。
-- 为什么独立成表而不是写 agent_memories：
--   agent_memories 会被向量化并当作长期记忆召回，会话摘要混进去会污染记忆检索；
--   这里按 session 一行（upsert），只做上下文压缩的权威副本与审计。

CREATE TABLE IF NOT EXISTS session_context_summaries (
  session_id      VARCHAR(64)     NOT NULL COMMENT '会话标识，主键（与 sessions.session_id 一致）',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '会话绑定的 Agent ID',
  content         TEXT            NOT NULL COMMENT '结构化摘要正文（目标/已完成/关键事实/未决问题/工具结论）',
  strategy        VARCHAR(20)     NOT NULL COMMENT '生成策略：rules=确定性裁剪 / llm=模型摘要 / mixed=规则后仍超限再调模型',
  before_tokens   INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '压缩前短期记忆 token 估算',
  after_tokens    INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '压缩后（摘要+保留消息）token 估算',
  source_messages INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '压缩掉的原始消息条数',
  kept_messages   INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '保留的最近原文条数',
  model           VARCHAR(50)     DEFAULT NULL COMMENT 'llm 策略使用的模型名（rules 时为空）',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '首次压缩时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最近一次压缩时间',
  PRIMARY KEY (session_id),
  KEY idx_session_summaries_user_agent (user_id, agent_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话上下文摘要（手动/自动压缩产物）';
