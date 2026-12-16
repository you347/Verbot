-- ============================================================================
-- Verbot 演示数据（可选，默认不导入）
-- ----------------------------------------------------------------------------
-- 用途：仅用于开发/演示环境，提供 1 个演示账号 + 1 个演示 API Key（占位）
--       + 1 个演示 Agent「百炼助手」+ 工具绑定 + user_settings。
--
-- 安全说明（重要）：
--   · 演示账号口令是仓库内公开的固定值，禁止随安装包/生产环境导入；
--   · 发布安装包首次启动改用本机验证码注册（VERBOT_AUTH_LOCAL_CODE_ENABLED=true，
--     Java 仅监听 127.0.0.1，验证码只回显给本机请求）；
--   · api_keys.encrypted_key 是明确的占位串，不是真实密文；
--   · agent_configs.workspace_path 是占位值 C:/Users/Public/VerbotDemo，
--     导入后执行 scripts/setup-demo.ps1 改写为本机 demo-workspace/ 绝对路径。
--
-- 导入方式（须先导入 database/seed.sql）：
--   mysql ... --database=verbot --execute="source database/demo/seed-demo.sql"
--   或直接执行：.\scripts\setup-demo.ps1（会自动导入本文件并改写路径）
--
-- 幂等：使用 UPSERT / NOT EXISTS 收敛，可重复执行。
-- ============================================================================

-- 演示用户（仅作演示 Agent 的外键父行）
INSERT INTO users (username, password_hash, phone, phone_code, email, status, is_deleted)
VALUES (
  'demo',
  '$2b$10$yyH6o9P3FXhUnpjsW75Up.uhxLlx4wfAn1rjL/Lboc9mxY6U/z8wO',
  '13800000000',
  '+86',
  'demo@example.com',
  1,
  0
)
ON DUPLICATE KEY UPDATE
  status     = VALUES(status),
  is_deleted = VALUES(is_deleted);

-- 演示 API Key（占位，供演示 Agent 的 api_key_id 外键引用；is_active=0 表示非可用密钥）
INSERT INTO api_keys (user_id, provider, alias, encrypted_key, key_mask, model_name, is_active)
SELECT
  u.id,
  'bailian',
  '演示密钥（占位）',
  'bgYjX3uVJaiVbYNRzTWa5CpelkTxMXIkSgBPe1Yk1Q9ylb+OepgzkQ/LVDw+hoSKZaLE9w==',
  'sk-demo-****',
  'qwen-plus',
  0
FROM users u
WHERE u.username = 'demo'
  AND NOT EXISTS (
    SELECT 1 FROM api_keys k WHERE k.user_id = u.id AND k.key_mask = 'sk-demo-****'
  );

-- 演示 Agent（P1 文件助手；workspace_path 指向本机真实存在的目录）
INSERT INTO agent_configs (
  user_id, name, role_description, system_prompt, api_key_id, model_name,
  max_turns, memory_enabled, temperature, workspace_path, status, is_deleted, expire_at
)
SELECT
  u.id,
  '百炼助手',
  'P1 演示用的文件助手 Agent：帮助用户检索、读取与整理本地工作区内的文件。',
  '你是一个本地文件助手。用户会让你查看工作区内的文件并做整理。请先使用 file_search 定位文件，再用 file_read 读取内容；所有文件操作都必须限制在 workspace_path 指定的目录内。',
  k.id,
  'qwen-plus',
  20,
  1,
  0.70,
  'C:/Users/Public/VerbotDemo',
  'idle',
  0,
  NULL
FROM users u
JOIN api_keys k ON k.user_id = u.id AND k.key_mask = 'sk-demo-****'
WHERE u.username = 'demo'
  AND NOT EXISTS (
    SELECT 1 FROM agent_configs a WHERE a.user_id = u.id AND a.name = '百炼助手'
  );

-- 演示 Agent 技能绑定（tools 全量；含精确编辑/检索、Browser、Ask/Todo、Kwey/Office/DayMind）
-- 依据 P1落地设计 §4.8：`_select_enabled_skill_specs` 取 agent_skills 绑定 ∩ registry 已启用，
--   只把 is_active 改成 1 而不绑定，exec 工具在运行时拿不到。
-- 实际防线在沙箱门禁与单步许可，不在绑定这一层。
INSERT IGNORE INTO agent_tools (agent_id, tool_id)
SELECT a.id, t.id
FROM agent_configs a
JOIN tools t ON t.is_active = 1
WHERE a.name = '百炼助手'
  AND a.user_id = (SELECT id FROM users WHERE username = 'demo');

-- 演示用户设置（播报开关 / 音量 / 播报场景 / 主题 / 语言 / 工作区白名单）
INSERT INTO user_settings (user_id, tts_enabled, tts_volume, tts_scenes, theme, language, workspace_paths)
SELECT
  id,
  1,
  80,
  '{"error":true,"waiting_input":true,"done":false,"status_change":true}',
  'dark',
  'zh-CN',
  '["C:/Users/Public/VerbotDemo"]'
FROM users
WHERE username = 'demo'
ON DUPLICATE KEY UPDATE
  tts_enabled     = VALUES(tts_enabled),
  tts_volume      = VALUES(tts_volume),
  tts_scenes      = VALUES(tts_scenes),
  theme           = VALUES(theme),
  language        = VALUES(language),
  workspace_paths = VALUES(workspace_paths);
