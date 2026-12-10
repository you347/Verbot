-- 2026-12-10 agent context & avatar（additive）
-- 口径：
--   1. max_context_tokens：Agent 级上下文预算（token）；NULL=沿用全局压缩；
--   2. avatar_type / avatar_color：AgentAvatar 的体型与颜色；NULL=按 id/name 稳定派生/用体型自带色；
--   3. 只加列与 CHECK，不改任何既有列/索引，不影响旧数据。

ALTER TABLE agent_configs
  ADD COLUMN max_context_tokens INT UNSIGNED DEFAULT NULL
    COMMENT 'Agent 级上下文预算（token）；NULL=沿用全局压缩'
    AFTER max_turns,
  ADD COLUMN avatar_type VARCHAR(20) DEFAULT NULL
    COMMENT 'BotAvatar 体型；NULL=按 id/name 稳定派生'
    AFTER max_context_tokens,
  ADD COLUMN avatar_color VARCHAR(20) DEFAULT NULL
    COMMENT 'BotAvatar 身体颜色（#rrggbb）；NULL=用体型自带色'
    AFTER avatar_type;

ALTER TABLE agent_configs
  ADD CONSTRAINT chk_agent_configs_max_context_tokens
  CHECK (max_context_tokens IS NULL OR max_context_tokens BETWEEN 4000 AND 2000000);
