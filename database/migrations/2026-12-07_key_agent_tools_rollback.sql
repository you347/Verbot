SET NAMES utf8mb4;

-- 2026-12-07: 回滚关键 Agent 工具（仅删除本迁移新增的 7 个工具及其绑定）。
DELETE at FROM agent_tools at
JOIN tools t ON t.id = at.tool_id
WHERE t.tool_code IN (
  'file_edit','apply_patch','grep','code_search','browser','ask_user','todo'
);

DELETE FROM tools WHERE tool_code IN (
  'file_edit','apply_patch','grep','code_search','browser','ask_user','todo'
);