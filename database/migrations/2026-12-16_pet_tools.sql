-- 2026-12-16_pet_tools.sql
-- 桌宠动作工具（AI 自主控制）：注册 4 个内置工具并绑定到现有 Agent。
-- 幂等：INSERT ... ON DUPLICATE KEY UPDATE / INSERT IGNORE，可重复执行。
-- 风险等级：low（不改文件、不执行命令，只驱动桌面浮窗；工具层已有 800ms 冷却与限速）。

INSERT INTO tools (tool_code, name, description, parameters, risk_level, phase, is_active) VALUES
('pet_emote', '桌宠表情',
 '让桌面宠物换一个表情（neutral/happy/excited/sad/worried/shy），约 2.4 秒后回落；只在情绪反馈或任务节点使用，不要连续调用。',
 JSON_OBJECT('emotion', 'string（6 选 1）'), 'low', 'P1', 1),
('pet_motion', '桌宠动作',
 '让桌面宠物播一个动作：greet/nod/bow/sway/bob；用于打招呼、确认、致歉等场景，一次回复最多一次。',
 JSON_OBJECT('clip', 'string（5 选 1）'), 'low', 'P1', 1),
('pet_say', '桌宠说话',
 '让桌面宠物在气泡里说一句不超过 80 字的短话，可同时换表情；不要复述完整回答。',
 JSON_OBJECT('text', 'string（≤80 字）', 'emotion', 'string（可选，6 选 1）'), 'low', 'P1', 1),
('pet_move', '桌宠移动',
 '把桌面宠物移到屏幕坐标（物理像素）；越界会被钳制到显示器工作区，撞安全区会自动找最近合法点；不要频繁移动。',
 JSON_OBJECT('x', 'integer', 'y', 'integer', 'duration_ms', 'integer（0-2000）'), 'low', 'P1', 1)
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  description = VALUES(description),
  parameters = VALUES(parameters),
  risk_level = VALUES(risk_level),
  is_active = VALUES(is_active);

-- 现有 Agent 默认启用这 4 个工具（与 2026-12-06 的“全部启用工具”口径一致）。
INSERT IGNORE INTO agent_tools (agent_id, tool_id)
SELECT a.id, t.id
FROM agent_configs a
CROSS JOIN tools t
WHERE a.is_deleted = 0
  AND t.is_active = 1
  AND t.tool_code IN ('pet_emote', 'pet_motion', 'pet_say', 'pet_move');
