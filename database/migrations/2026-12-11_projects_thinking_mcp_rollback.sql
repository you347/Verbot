-- 2026-12-11 projects / thinking / mcp 回滚（additive 的反向操作）
-- 注意：项目归属回填不可逆（sessions.project_id 会随列删除一起丢弃）。

ALTER TABLE user_settings
  DROP COLUMN ui_prefs_json,
  DROP COLUMN default_thinking_level;

DROP TABLE IF EXISTS agent_mcp_servers;
DROP TABLE IF EXISTS mcp_servers;

ALTER TABLE agent_configs
  DROP COLUMN thinking_level;

ALTER TABLE models
  DROP COLUMN thinking_budget_max,
  DROP COLUMN thinking_levels,
  DROP COLUMN thinking_mode,
  DROP COLUMN context_window;

ALTER TABLE sessions
  DROP INDEX idx_sessions_project,
  DROP COLUMN project_id;

DROP TABLE IF EXISTS projects;
