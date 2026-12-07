SET NAMES utf8mb4;

-- 2026-12-07: 补齐关键 Agent 工具
--   file_edit / apply_patch / grep / code_search / browser / ask_user / todo
-- 只增不改：不删除现有工具与绑定；新工具绑定到所有未删除 Agent。
-- 回滚见 2026-12-07_key_agent_tools_rollback.sql。

INSERT INTO tools (tool_code, name, description, parameters, phase, is_active) VALUES
(
  'file_edit',
  '精确文件编辑',
  '按 old_text → new_text 精确替换文件内容，默认要求唯一命中；支持 replace_all 与期望命中数校验。适用场景：修改代码/配置中的一小段，避免整文件覆盖。',
  '{"path":"string","old_text":"string","new_text":"string","replace_all":"boolean","expected_replacements":"int"}',
  'P1',
  1
),
(
  'apply_patch',
  '补丁应用',
  '应用标准 unified diff（@@ hunk），任一 hunk 上下文不匹配即整体拒绝，不做部分写入。适用场景：多段精确修改、复用代码评审补丁。',
  '{"path":"string","patch":"string"}',
  'P1',
  1
),
(
  'grep',
  '内容检索',
  '按内容或正则检索工作区文本，返回文件、行号、列号与预览；跳过二进制、密钥文件和依赖/构建目录。适用场景：定位报错文本、查找配置项、确认调用点。',
  '{"path":"string","pattern":"string","glob":"string","recursive":"boolean","case_sensitive":"boolean","regex":"boolean","max_results":"int","context_lines":"int"}',
  'P1',
  1
),
(
  'code_search',
  '代码符号检索',
  '按符号名检索定义与引用，返回结构化命中并标记疑似定义行。适用场景：先定位函数/类，再用 file_read/file_edit 精确处理。',
  '{"query":"string","path":"string","language":"string","max_results":"int"}',
  'P1',
  1
),
(
  'browser',
  '动态浏览器',
  '在联网 Playwright 沙箱中执行动态网页动作：open/click/fill/press/wait/select/check/screenshot/extract。适用场景：JS 渲染页面、登录后操作、填表与截图（高危：需沙箱镜像，且每次调用需人工确认）。',
  '{"actions":"array<object>"}',
  'P2',
  1
),
(
  'ask_user',
  '向用户追问',
  '信息不足时发结构化澄清卡（最多 3 问，可带选项与跳过默认值）并等待用户作答。适用场景：缺少目标路径、范围、偏好或确认项，且无法从工作区自行查证。',
  '{"questions":"array<object>","question":"string","context":"string"}',
  'P1',
  1
),
(
  'todo',
  '任务待办状态',
  '维护当前长任务的待办/计划状态（list/write/add/update/clear），Redis 持久化，跨轮次可恢复。适用场景：多步长任务、需要持续追踪完成度与阻塞项。',
  '{"action":"string","items":"array<object>","id":"string","status":"string","content":"string"}',
  'P1',
  1
)
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  description = VALUES(description),
  parameters = VALUES(parameters),
  phase = VALUES(phase),
  is_active = VALUES(is_active);

UPDATE tools SET risk_level = 'low' WHERE tool_code IN ('grep','code_search','ask_user','todo');
UPDATE tools SET risk_level = 'high' WHERE tool_code IN ('file_edit','apply_patch','browser');

INSERT IGNORE INTO agent_tools (agent_id, tool_id)
SELECT a.id, t.id
FROM agent_configs a
CROSS JOIN tools t
WHERE a.is_deleted = 0
  AND t.tool_code IN (
    'file_edit','apply_patch','grep','code_search','browser','ask_user','todo'
  );