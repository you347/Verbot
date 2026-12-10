-- 2026-12-10 agent context & avatar rollback
ALTER TABLE agent_configs
  DROP CHECK chk_agent_configs_max_context_tokens;

ALTER TABLE agent_configs
  DROP COLUMN avatar_color,
  DROP COLUMN avatar_type,
  DROP COLUMN max_context_tokens;
