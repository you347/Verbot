-- 2026-12-16_pet_tools_rollback.sql
-- 回滚桌宠动作工具：先解绑再删工具（顺序不可反，否则留下悬空关联）。

DELETE at FROM agent_tools at
JOIN tools t ON t.id = at.tool_id
WHERE t.tool_code IN ('pet_emote', 'pet_motion', 'pet_say', 'pet_move');

DELETE FROM tools
WHERE tool_code IN ('pet_emote', 'pet_motion', 'pet_say', 'pet_move');
