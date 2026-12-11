-- 2026-12-11 projects / thinking / mcp（additive）
-- 口径：
--   1. projects：项目 = 本地文件夹工作区；sessions.project_id 归属项目；
--      历史会话按 (user_id, workspace_path) 自动建项目并回填，无工作区会话归入「未归档」。
--   2. models：context_window（模型最大上下文）+ thinking_mode / thinking_levels / thinking_budget_max
--      （思考档位是模型能力元数据，前端只渲染支持的档位）。
--   3. agent_configs.thinking_level：Agent 级思考档位覆盖；NULL=跟随模型默认。
--   4. mcp_servers / agent_mcp_servers：MCP 服务器与 Agent 绑定；凭据由 Java 加密后落库。
--   5. user_settings：default_thinking_level（全局默认档位）、ui_prefs_json（字体等 UI 偏好）。
--   全部为加列/加表，不改既有列语义（max_context_tokens 语义改为「覆盖模型窗口」，NULL=模型最大值）。

-- ---------------------------------------------------------------------------
-- 1. projects
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS projects (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '项目ID，主键',
  user_id        BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，逻辑关联 users.id',
  name           VARCHAR(100)    NOT NULL COMMENT '项目名称（可重命名）',
  workspace_path VARCHAR(500)    NOT NULL DEFAULT '' COMMENT '项目工作区绝对路径；未归档项目为空串',
  pinned         TINYINT         NOT NULL DEFAULT 0 COMMENT '置顶：0-否 1-是',
  archived       TINYINT         NOT NULL DEFAULT 0 COMMENT '归档：0-正常 1-已归档（侧栏隐藏）',
  sort_order     INT             NOT NULL DEFAULT 0 COMMENT '排序（小在前；同置顶状态内生效）',
  is_inbox       TINYINT         NOT NULL DEFAULT 0 COMMENT '是否「未归档」系统项目：1=是（每用户一个）',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  deleted_at     DATETIME        DEFAULT NULL COMMENT '软删除时间；NULL=正常',
  PRIMARY KEY (id),
  KEY idx_projects_user_list (user_id, deleted_at, archived, pinned, sort_order),
  KEY idx_projects_user_path (user_id, workspace_path)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='项目表（项目=本地文件夹工作区）';

ALTER TABLE sessions
  ADD COLUMN project_id BIGINT UNSIGNED DEFAULT NULL
    COMMENT '所属项目ID，逻辑关联 projects.id；NULL=未归档'
    AFTER agent_id,
  ADD KEY idx_sessions_project (project_id, is_deleted, status, last_message_at);

-- 1.1 按 (user_id, workspace_path) 回填项目（名称取路径最后一段）
INSERT INTO projects (user_id, name, workspace_path, pinned, archived, sort_order, is_inbox, created_at, updated_at)
SELECT s.user_id,
       SUBSTRING_INDEX(
         TRIM(TRAILING '/' FROM REPLACE(TRIM(s.workspace_path), '\\', '/')),
         '/', -1
       ) AS name,
       s.workspace_path,
       0, 0, 0, 0,
       MIN(s.created_at), NOW()
FROM sessions s
WHERE s.workspace_path IS NOT NULL
  AND TRIM(s.workspace_path) <> ''
GROUP BY s.user_id, s.workspace_path;

UPDATE projects SET name = CONCAT('项目-', id) WHERE name IS NULL OR name = '';

UPDATE sessions s
JOIN projects p
  ON p.user_id = s.user_id
 AND p.workspace_path = s.workspace_path
 AND p.deleted_at IS NULL
SET s.project_id = p.id
WHERE s.project_id IS NULL
  AND s.workspace_path IS NOT NULL
  AND TRIM(s.workspace_path) <> '';

-- 1.2 每个有会话的用户补一个「未归档」系统项目（LEFT JOIN 避免自表子查询）
INSERT INTO projects (user_id, name, workspace_path, pinned, archived, sort_order, is_inbox)
SELECT DISTINCT s.user_id, '未归档', '', 0, 0, 999999, 1
FROM sessions s
LEFT JOIN projects p
  ON p.user_id = s.user_id
 AND p.is_inbox = 1
 AND p.deleted_at IS NULL
WHERE p.id IS NULL;

UPDATE sessions s
JOIN projects p
  ON p.user_id = s.user_id
 AND p.is_inbox = 1
 AND p.deleted_at IS NULL
SET s.project_id = p.id
WHERE s.project_id IS NULL;

-- ---------------------------------------------------------------------------
-- 2. models：上下文窗口与思考档位
-- ---------------------------------------------------------------------------
ALTER TABLE models
  ADD COLUMN context_window INT UNSIGNED NOT NULL DEFAULT 128000
    COMMENT '模型最大上下文窗口（token）；会话上下文滑杆上限以此为准'
    AFTER base_url,
  ADD COLUMN thinking_mode VARCHAR(24) NOT NULL DEFAULT 'none'
    COMMENT '思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget'
    AFTER enable_thinking,
  ADD COLUMN thinking_levels VARCHAR(64) NOT NULL DEFAULT ''
    COMMENT '支持的思考档位 CSV（off,low,medium,high,xhigh）；空=不支持调档'
    AFTER thinking_mode,
  ADD COLUMN thinking_budget_max INT UNSIGNED DEFAULT NULL
    COMMENT '「极高」档对应的思考 token 预算上限；NULL=按厂商默认'
    AFTER thinking_levels;

-- 2.1 已开启 thinking 的模型补档位；常见模型按名称给上下文窗口预设（用户可在模型管理改）
UPDATE models
SET thinking_mode = 'enable_thinking',
    thinking_levels = 'low,medium,high,xhigh',
    thinking_budget_max = COALESCE(thinking_budget_max, 16384)
WHERE enable_thinking = 1;

UPDATE models
SET thinking_mode = 'enable_thinking',
    thinking_levels = 'low,medium,high,xhigh',
    thinking_budget_max = COALESCE(thinking_budget_max, 8192)
WHERE enable_thinking = 0
  AND (LOWER(model_name) LIKE '%qwen%'
    OR LOWER(model_name) LIKE '%deepseek%'
    OR LOWER(model_name) LIKE '%glm%');

UPDATE models
SET thinking_mode = 'reasoning_effort',
    thinking_levels = 'low,medium,high'
WHERE enable_thinking = 0
  AND (LOWER(model_name) LIKE '%gpt-5%'
    OR LOWER(model_name) LIKE '%o1%'
    OR LOWER(model_name) LIKE '%o3%'
    OR LOWER(model_name) LIKE '%o4%');

UPDATE models
SET context_window = CASE
  WHEN LOWER(model_name) LIKE '%gemini%'   THEN 1048576
  WHEN LOWER(model_name) LIKE '%claude%'   THEN 200000
  WHEN LOWER(model_name) LIKE '%gpt-4.1%'  THEN 1048576
  WHEN LOWER(model_name) LIKE '%gpt-5%'    THEN 400000
  WHEN LOWER(model_name) LIKE '%qwen%'     THEN 262144
  WHEN LOWER(model_name) LIKE '%deepseek%' THEN 131072
  WHEN LOWER(model_name) LIKE '%glm%'      THEN 204800
  ELSE context_window
END;

-- ---------------------------------------------------------------------------
-- 3. agent_configs：Agent 级思考档位覆盖
-- ---------------------------------------------------------------------------
ALTER TABLE agent_configs
  ADD COLUMN thinking_level VARCHAR(16) DEFAULT NULL
    COMMENT 'Agent 级思考档位覆盖：off/low/medium/high/xhigh；NULL=跟随模型默认'
    AFTER max_context_tokens;

-- ---------------------------------------------------------------------------
-- 4. mcp_servers / agent_mcp_servers
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mcp_servers (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MCP 服务器ID，主键',
  user_id             BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，逻辑关联 users.id',
  name                VARCHAR(64)     NOT NULL COMMENT '服务器名称（工具命名空间 mcp__<name>__<tool>）',
  preset_key          VARCHAR(32)     DEFAULT NULL COMMENT '预设模板：gitee / qqmail / NULL=自定义',
  transport           VARCHAR(16)     NOT NULL DEFAULT 'stdio' COMMENT '传输：stdio / http',
  command             VARCHAR(255)    DEFAULT NULL COMMENT 'stdio 启动命令',
  args_json           JSON            DEFAULT NULL COMMENT 'stdio 启动参数数组',
  url                 VARCHAR(500)    DEFAULT NULL COMMENT 'http 端点 URL',
  env_encrypted       TEXT            DEFAULT NULL COMMENT 'stdio 环境变量 JSON 的密文（含凭据）',
  headers_encrypted   TEXT            DEFAULT NULL COMMENT 'http 请求头 JSON 的密文（含凭据）',
  allowed_tools_json  JSON            DEFAULT NULL COMMENT '允许暴露的工具名数组；NULL=全部',
  enabled             TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：1=启用 0=停用',
  last_status         VARCHAR(16)     DEFAULT NULL COMMENT '最近一次连接测试结果：ok / error；NULL=未测试',
  last_error          VARCHAR(500)    DEFAULT NULL COMMENT '最近一次连接失败原因（截断≤500字符）',
  is_deleted          TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0-正常 1-已删除',
  deleted_at          DATETIME        DEFAULT NULL COMMENT '软删除时间',
  created_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_mcp_servers_user (user_id, is_deleted, enabled),
  KEY idx_mcp_servers_preset (preset_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 服务器配置表';

CREATE TABLE IF NOT EXISTS agent_mcp_servers (
  agent_id   BIGINT UNSIGNED NOT NULL COMMENT 'Agent ID，逻辑关联 agent_configs.id',
  server_id  BIGINT UNSIGNED NOT NULL COMMENT 'MCP 服务器 ID，逻辑关联 mcp_servers.id',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '绑定时间',
  PRIMARY KEY (agent_id, server_id),
  KEY idx_agent_mcp_servers_server (server_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent 与 MCP 服务器绑定表';

-- ---------------------------------------------------------------------------
-- 5. user_settings：全局默认思考档位与 UI 偏好
-- ---------------------------------------------------------------------------
ALTER TABLE user_settings
  ADD COLUMN default_thinking_level VARCHAR(16) DEFAULT NULL
    COMMENT '全局默认思考档位；Agent/模型都未指定时生效'
    AFTER default_token_budget,
  ADD COLUMN ui_prefs_json TEXT DEFAULT NULL
    COMMENT 'UI 偏好 JSON（字体等；本机 localStorage 为准，云端仅备份）'
    AFTER default_thinking_level;
