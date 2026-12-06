-- 回滚 2026-12-06_tools_skills_split.sql
-- 警告：会删除拆分后新建的工作流技能及绑定，只能恢复到「工具存放在 skills 表」的旧结构。

DROP TABLE IF EXISTS agent_skills;
DROP TABLE IF EXISTS skills;

RENAME TABLE agent_tools TO agent_skills, tools TO skills;

ALTER TABLE skills
  CHANGE COLUMN tool_code skill_code VARCHAR(30) NOT NULL COLLATE utf8mb4_bin,
  DROP COLUMN risk_level,
  RENAME INDEX uk_tools_tool_code TO uk_skills_skill_code;

ALTER TABLE agent_skills
  CHANGE COLUMN tool_id skill_id BIGINT UNSIGNED NOT NULL,
  RENAME INDEX uk_agent_tools_agent_id_tool_id TO uk_agent_skills_agent_id_skill_id;