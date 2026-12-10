-- 2026-12-10 models 回滚：先摘 Agent 引用，再删索引/列/表
ALTER TABLE agent_configs DROP INDEX idx_agent_configs_model_id;
ALTER TABLE agent_configs DROP COLUMN model_id;
ALTER TABLE agent_configs
  MODIFY COLUMN model_name VARCHAR(50) DEFAULT NULL
  COMMENT '覆盖 API Key 默认模型（可选）';
ALTER TABLE llm_usage
  MODIFY COLUMN model_name VARCHAR(50) NOT NULL
  COMMENT '模型名（如 qwen-plus）';
DROP TABLE IF EXISTS models;
