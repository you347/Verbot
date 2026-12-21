-- ============================================================================
-- Verbot 数据库结构初始化脚本（schema.sql）
-- ----------------------------------------------------------------------------
-- 用途   ：创建 Verbot 项目 MySQL 库 `verbot` 及其全部 25 张表（原始 17 + 增量 8）
-- 依据   ：doc/电子规划/p0/数据库设计.html（权威文档：字段定义 / 索引策略 / Redis 键设计）
--          doc/架构决策记录.md「六、数据归属」「七、命名规范（D5）」
--          doc/电子规划/p0/API接口文档.docx 第二节「认证」（手机号+验证码注册/登录/重置）
-- 数据库 ：MySQL 8.0+ / InnoDB / utf8mb4 / utf8mb4_unicode_ci
-- 生成日期：2026-09-22（2026-09-24 增补手机号认证与验证码表）
-- ----------------------------------------------------------------------------
-- 【重要提醒】
--   本文件是「初始化脚本」，每张表建表前都会执行 DROP TABLE IF EXISTS，
--   运行后会清空库内既有数据，仅用于全新环境初始化或开发环境重建，禁止在生产库直接执行。
--
-- 【命名规范】
--   本项目所有表名与列名统一使用 snake_case（下划线小写），禁止驼峰。
--   - 主键统一为 id BIGINT UNSIGNED AUTO_INCREMENT
--   - 外键命名 fk_{表名}_{字段名}；普通索引 idx_{表名}_{字段名}；唯一索引 uk_{表名}_{字段名}
--   - 全部外键约束在全部建表语句之后统一用 ALTER TABLE 添加，避免建表顺序依赖问题
--
-- 【废弃表名说明】
--   本脚本不创建任何历史遗留表，表清单严格以 数据库设计.html 的 16 张表为准，
--   无任何复数形式的历史 Agent 表、无统一的用户记忆表、无独立操作日志表、无 Agent 状态表。
--
-- 【不在本文件范围内】
--   Agent 实时状态、任务进度、全局短期记忆等存放于 Redis，不属于 MySQL 结构；
--   ChromaDB 向量数据存放于本地目录 ./data/chroma_db，不属于 MySQL 结构。
-- ============================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

CREATE DATABASE IF NOT EXISTS verbot
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE verbot;


-- ============================================================================
-- 一、业务域表（users / verification_codes / api_keys / user_settings）
--     注：outputs、notifications 虽属业务域，但依赖 agent_configs 与 tasks，
--         为保证「被引用表先建」，统一放到「三、Agent 运行域」之后创建。
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. users — 用户表
--     认证方式（API接口文档 第二节）：账号+密码 / 手机号+短信验证码 / 邮箱+邮箱验证码
--     注册必填：username + password + 手机号或邮箱二选一（对应验证码验证）
--     手机号与邮箱均不强制绑定；未绑定项为 NULL，后续可在设置页 bind-email 补绑
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS users;
CREATE TABLE users (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '用户ID，主键',
  username      VARCHAR(50)     NOT NULL COMMENT '账号（类似昵称，3-50 字符，全局唯一）',
  password_hash VARCHAR(255)    NOT NULL COMMENT 'BCrypt 加密后的密码哈希（cost=10，禁止明文/可逆加密存储）',
  phone         VARCHAR(20)     DEFAULT NULL COMMENT '手机号（可选绑定，注册未填或邮箱注册时为 NULL；登录/找回密码凭证）。默认中国大陆 11 位；含国际区号时存 E.164 形态如 +8613800138000',
  phone_code    VARCHAR(8)      DEFAULT '+86' COMMENT '手机号国际区号，默认 +86（中国大陆）',
  phone_verified_at DATETIME    DEFAULT NULL COMMENT '手机号完成验证的时间（注册成功即写入）',
  email         VARCHAR(100)    DEFAULT NULL COMMENT '邮箱（可选绑定，可用于登录与找回密码；未绑定时为 NULL）',
  email_verified_at DATETIME    DEFAULT NULL COMMENT '邮箱完成验证的时间（bind-email 成功即写入）',
  avatar_url    VARCHAR(500)    DEFAULT NULL COMMENT '头像文件路径',
  birthday      DATE            DEFAULT NULL COMMENT '生日（可选；填写时必须早于今天且年龄大于 8 岁）',
  status        TINYINT         NOT NULL DEFAULT 1 COMMENT '账号状态：1=正常 0=禁用（管理员封禁，用户不可自解）',
  is_deleted    TINYINT         NOT NULL DEFAULT 0 COMMENT '注销标记：1=已注销（软注销，注销后全部关联数据不可见）',
  deleted_at    DATETIME        DEFAULT NULL COMMENT '注销时间（软注销起算，保留 30 天后由定时任务物理清除）',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  last_login_at DATETIME        DEFAULT NULL COMMENT '最后登录时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_username (username),
  UNIQUE KEY uk_users_phone (phone),
  UNIQUE KEY uk_users_email (email),
  KEY idx_users_is_deleted_deleted_at (is_deleted, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户表';

-- ----------------------------------------------------------------------------
-- 1.1 verification_codes — 验证码表（短信 / 邮箱通用）
--     支撑 /api/v1/auth/send-code 与注册、登录、重置密码、绑定/解绑手机邮箱等校验流程
--     安全约定：库中只存验证码的 SHA-256 摘要，不存明文；过期与使用状态双重校验
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS verification_codes;
CREATE TABLE verification_codes (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '验证码记录ID，主键',
  user_id     BIGINT UNSIGNED DEFAULT NULL COMMENT '关联用户ID，外键→users.id（注册场景用户尚未创建，为 NULL）',
  target      VARCHAR(120)    NOT NULL COMMENT '接收方：手机号或邮箱',
  target_type VARCHAR(10)     NOT NULL COMMENT '接收方类型：phone/email',
  scene       VARCHAR(30)     NOT NULL COMMENT '用途：register/login/reset_password/bind_email/bind_phone/unbind_phone/unbind_email',
  code_hash   CHAR(64)        NOT NULL COMMENT '验证码明文的 SHA-256 十六进制摘要（禁止存明文）',
  expires_at  DATETIME        NOT NULL COMMENT '过期时间（签发后 5 分钟）',
  used        TINYINT         NOT NULL DEFAULT 0 COMMENT '是否已使用：1=已核销（同一码不可复用）',
  used_at     DATETIME        DEFAULT NULL COMMENT '核销时间',
  attempts    TINYINT         NOT NULL DEFAULT 0 COMMENT '已校验失败次数（达到 5 次即作废，防暴力枚举）',
  send_ip     VARCHAR(45)     DEFAULT NULL COMMENT '签发请求来源 IP（IPv4/IPv6），用于风控限流',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_verification_codes_target_scene (target, scene),
  KEY idx_verification_codes_expires_at (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='验证码表（短信/邮箱通用）';

-- ----------------------------------------------------------------------------
-- 2. api_keys — API 密钥管理表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS api_keys;
CREATE TABLE api_keys (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '密钥ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  provider      VARCHAR(30)     NOT NULL COMMENT '模型提供商：bailian/qwen/deepseek/claude（P0 默认 bailian）',
  alias         VARCHAR(50)     NOT NULL COMMENT '用户自定义别名',
  encrypted_key VARCHAR(512)    NOT NULL COMMENT 'AES-256-GCM 加密后的 API Key 密文（密钥不落库）',
  key_mask      VARCHAR(20)     NOT NULL COMMENT '掩码显示用（如 sk-***xyz）',
  model_name    VARCHAR(50)     NOT NULL COMMENT '默认模型名（如 qwen3.8-flash）',
  base_url      VARCHAR(200)    DEFAULT NULL COMMENT 'API 基础 URL（可选自定义）',
  is_active     TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：1=启用 0=禁用',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_api_keys_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='API密钥管理表';

-- ----------------------------------------------------------------------------
-- 2.1 models — 用户添加的模型（与 api_keys 解耦：一把 Key 可挂多个模型）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS models;
CREATE TABLE models (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '模型ID，主键',
  user_id          BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  api_key_id       BIGINT UNSIGNED NOT NULL COMMENT '归属 API Key ID，外键→api_keys.id（建后不可改）',
  provider         VARCHAR(30)     NOT NULL COMMENT '模型提供商（建时从 API Key 复制）',
  model_name       VARCHAR(100)    NOT NULL COMMENT '传给 LLM 的真实模型名',
  display_name     VARCHAR(50)     NOT NULL COMMENT '界面展示名',
  base_url         VARCHAR(200)    DEFAULT NULL COMMENT 'API 基础 URL；NULL=继承 API Key',
  context_window   INT UNSIGNED    NOT NULL DEFAULT 128000 COMMENT '模型最大上下文窗口（token）；会话上下文滑杆上限以此为准',
  supports_vision  TINYINT         NOT NULL DEFAULT 0 COMMENT '是否支持图像输入：1=是 0=否',
  enable_thinking  TINYINT         NOT NULL DEFAULT 0 COMMENT 'chat/reasoning 档是否透传 thinking：1=是 0=否',
  thinking_mode    VARCHAR(24)     NOT NULL DEFAULT 'none' COMMENT '思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget',
  thinking_levels  VARCHAR(64)     NOT NULL DEFAULT '' COMMENT '支持的思考档位 CSV（off,low,medium,high,xhigh）；空=不支持调档',
  thinking_budget_max INT UNSIGNED DEFAULT NULL COMMENT '「极高」档对应的思考 token 预算上限；NULL=按厂商默认',
  is_active        TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：1=启用 0=停用（停用后不可被选中/派发）',
  sort_order       INT             NOT NULL DEFAULT 0 COMMENT '输入条展示排序（小在前）',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_models_user_key_model (user_id, api_key_id, model_name),
  KEY idx_models_user_active (user_id, is_active, sort_order),
  KEY idx_models_api_key_id (api_key_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户添加的模型表';

-- ----------------------------------------------------------------------------
-- 3. user_settings — 用户设置表（与 users 一对一）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS user_settings;
CREATE TABLE user_settings (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '设置ID，主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id（一对一唯一）',
  tts_enabled     TINYINT         NOT NULL DEFAULT 1 COMMENT '语音播报开关：1=开启 0=关闭',
  tts_volume      TINYINT         NOT NULL DEFAULT 80 COMMENT '音量 0-100',
  tts_scenes      JSON            DEFAULT NULL COMMENT '播报场景配置，如 {"error":true,"waiting_input":true,"done":false,"status_change":true}',
  theme           VARCHAR(20)     NOT NULL DEFAULT 'dark' COMMENT '主题：dark/light',
  language        VARCHAR(10)     NOT NULL DEFAULT 'zh-CN' COMMENT '界面语言',
  default_token_budget INT        DEFAULT NULL COMMENT '新建任务的默认 token 预算（NULL=不限制）',
  default_thinking_level VARCHAR(16) DEFAULT NULL COMMENT '全局默认思考档位；Agent/模型都未指定时生效',
  ui_prefs_json   TEXT            DEFAULT NULL COMMENT 'UI 偏好 JSON（字体等；本机 localStorage 为准，云端仅备份）',
  workspace_paths JSON            DEFAULT NULL COMMENT '工作区路径白名单，如 ["C:/Users/.../Desktop","C:/Users/.../Documents"]',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_user_settings_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户设置表';


-- ============================================================================
-- 二、Agent 配置域表（agent_configs / skills / agent_skills）
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 4. agent_configs — 智能体配置表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS agent_configs;
CREATE TABLE agent_configs (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'Agent ID，主键',
  user_id          BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  name             VARCHAR(50)     NOT NULL COMMENT 'Agent 名称（如"百炼助手"）',
  role_description VARCHAR(500)    NOT NULL COMMENT '身份职能描述',
  system_prompt    TEXT            NOT NULL COMMENT '系统提示词',
  api_key_id       BIGINT UNSIGNED NOT NULL COMMENT '绑定的 API Key ID，外键→api_keys.id',
  model_id         BIGINT UNSIGNED DEFAULT NULL COMMENT '绑定的模型 ID，外键→models.id（NULL=沿用旧 api_key/model_name 口径）',
  model_name       VARCHAR(100)    DEFAULT NULL COMMENT '覆盖 API Key 默认模型（可选；由 model_id 同步写入，兼容旧数据）',
  max_turns        INT             NOT NULL DEFAULT 20 COMMENT '最大对话轮数',
  max_context_tokens INT UNSIGNED  DEFAULT NULL COMMENT 'Agent 级上下文预算（token）；NULL=模型最大上下文窗口',
  thinking_level   VARCHAR(16)     DEFAULT NULL COMMENT 'Agent 级思考档位覆盖：off/low/medium/high/xhigh；NULL=跟随模型默认',
  avatar_type      VARCHAR(20)     DEFAULT NULL COMMENT 'BotAvatar 体型；NULL=按 id/name 稳定派生',
  avatar_color     VARCHAR(20)     DEFAULT NULL COMMENT 'BotAvatar 身体颜色（#rrggbb）；NULL=用体型自带色',
  memory_enabled   TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用记忆系统：1=启用 0=关闭',
  temperature      DECIMAL(3,2)    NOT NULL DEFAULT 0.70 COMMENT 'LLM 温度参数',
  workspace_path   VARCHAR(500)    DEFAULT NULL COMMENT '工作区路径（文件操作白名单）',
  status           VARCHAR(20)     NOT NULL DEFAULT 'idle' COMMENT '持久化运行状态：idle/running/waiting_input/error/done（实时状态以 Redis 为准）',
  last_run_at      DATETIME        DEFAULT NULL COMMENT '最近运行时间',
  is_deleted       TINYINT         NOT NULL DEFAULT 0 COMMENT '回收站标记：0=正常存在 1=已进回收站（用户可恢复）',
  expire_at        DATETIME        DEFAULT NULL COMMENT '过期清除时间（is_deleted=1 时设为删除时间+2 天，恢复时置 NULL）',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_configs_user_id_is_deleted (user_id, is_deleted),
  KEY idx_agent_configs_user_id_status (user_id, status),
  KEY idx_agent_configs_is_deleted_expire_at (is_deleted, expire_at),
  KEY idx_agent_configs_model_id (model_id),
  CONSTRAINT chk_agent_configs_max_context_tokens
    CHECK (max_context_tokens IS NULL OR max_context_tokens BETWEEN 4000 AND 2000000)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='智能体配置表';

-- ----------------------------------------------------------------------------
-- 5. tools — 原子工具定义表（可执行能力）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS tools;
CREATE TABLE tools (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '工具ID，主键',
  tool_code   VARCHAR(30)     NOT NULL COLLATE utf8mb4_bin COMMENT '工具代码（区分大小写，全小写 snake_case），如 file_search',
  name        VARCHAR(50)     NOT NULL COMMENT '展示名称（中文）',
  description VARCHAR(500)    NOT NULL COMMENT '工具说明：用途与适用场景',
  parameters  JSON            DEFAULT NULL COMMENT '参数定义（JSON Schema 风格），如 {"path":"string","pattern":"string","recursive":"boolean"}',
  risk_level  VARCHAR(10)     NOT NULL DEFAULT 'medium' COMMENT '风险等级：low/medium/high',
  phase       VARCHAR(10)     NOT NULL COMMENT '引入阶段：P0/P1/P2',
  is_active   TINYINT         NOT NULL DEFAULT 1 COMMENT '是否可用：1=可用 0=停用',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_tools_tool_code (tool_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='原子工具定义表';

-- ----------------------------------------------------------------------------
-- 6. agent_tools — Agent 工具关联表（多对多；默认全部启用工具）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS agent_tools;
CREATE TABLE agent_tools (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '关联ID，主键',
  agent_id   BIGINT UNSIGNED NOT NULL COMMENT 'Agent ID，外键→agent_configs.id',
  tool_id    BIGINT UNSIGNED NOT NULL COMMENT '工具ID，外键→tools.id',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '绑定时间',
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_tools_agent_id_tool_id (agent_id, tool_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent工具关联表';

-- ----------------------------------------------------------------------------
-- 6.1 skills — 工作流技能定义表（方法论/编排，不直接执行）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS skills;
CREATE TABLE skills (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '技能ID，主键',
  skill_code     VARCHAR(40)     NOT NULL COLLATE utf8mb4_bin COMMENT '技能代码（全小写 snake_case），如 frontend_design',
  name           VARCHAR(80)     NOT NULL COMMENT '展示名称（中文）',
  description    VARCHAR(500)    NOT NULL COMMENT '技能说明：适用场景',
  trigger_text   VARCHAR(500)    DEFAULT NULL COMMENT '触发条件（自然语言）',
  workflow       TEXT            DEFAULT NULL COMMENT '执行步骤（自然语言或 DSL）',
  constraints    TEXT            DEFAULT NULL COMMENT '硬约束（注入 system prompt）',
  required_tools JSON            DEFAULT NULL COMMENT '依赖工具代码数组，如 ["web_search","office_docx_write"]',
  phase          VARCHAR(10)     NOT NULL DEFAULT 'P1' COMMENT '引入阶段：P0/P1/P2',
  is_active      TINYINT         NOT NULL DEFAULT 1 COMMENT '是否可用：1=可用 0=停用',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_skills_skill_code (skill_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工作流技能定义表';

-- ----------------------------------------------------------------------------
-- 6.2 agent_skills — Agent 工作流技能关联表（多对多）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS agent_skills;
CREATE TABLE agent_skills (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '关联ID，主键',
  agent_id   BIGINT UNSIGNED NOT NULL COMMENT 'Agent ID，外键→agent_configs.id',
  skill_id   BIGINT UNSIGNED NOT NULL COMMENT '技能ID，外键→skills.id',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '绑定时间',
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_skills_agent_id_skill_id (agent_id, skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent工作流技能关联表';


-- ============================================================================
-- 三、Agent 运行域表（tasks / task_steps / task_snapshots / conversation_logs）
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 7. tasks — 任务记录表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS tasks;
CREATE TABLE tasks (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '任务ID，主键',
  session_id     VARCHAR(64)     DEFAULT NULL COMMENT '会话标识：同一聊天区的多轮任务共用；NULL=独立任务（前端按 id 退化）',
  user_id        BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  agent_id       BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID，外键→agent_configs.id',
  title          VARCHAR(200)    NOT NULL COMMENT '任务标题（AI 生成或用户指定）',
  input_text     TEXT            NOT NULL COMMENT '用户输入文本',
  input_type     VARCHAR(10)     NOT NULL COMMENT '输入方式：text/voice',
  command_mode   VARCHAR(10)     NOT NULL COMMENT '命令模式：plan/goal',
  permission_mode VARCHAR(20)    DEFAULT NULL COMMENT '任务级权限模式：read_only/workspace_write/auto/danger_full_access；NULL=旧任务/未指定',
  workspace_path VARCHAR(500)    NOT NULL COMMENT '任务工作区（文件操作范围）',
  attachments    JSON            DEFAULT NULL COMMENT '附件列表，如 [{"type":"file","path":"..."},{"type":"skill","id":3},{"type":"output","id":5}]',
  token_budget   INT             DEFAULT NULL COMMENT '任务 token 预算（NULL=不限制；达 80% 提示，达 100% 停止）',
  budget_exceeded TINYINT        NOT NULL DEFAULT 0 COMMENT '是否因超出 token 预算而停止：0=否 1=是',
  plan_steps     JSON            DEFAULT NULL COMMENT '已确认的计划步骤，如 [{"order":1,"description":"读取 test.txt","tool":"file_read"}]（plan 模式；null 表示无计划）',
  plan_hash      CHAR(64)        DEFAULT NULL COMMENT '计划规范化 JSON 的 SHA-256（小写 hex；R-02；NULL=无计划/旧任务，确认时跳过校验）',
  plan_version   INT             NOT NULL DEFAULT 0 COMMENT '计划版本：每次生成/编辑 +1（R-02；与 plan_hash 同源更新）',
  status         VARCHAR(20)     NOT NULL DEFAULT 'created' COMMENT '任务状态：created/planning/executing/waiting_input/done/error/retrying/cancelled',
  result_summary TEXT            DEFAULT NULL COMMENT '任务结果摘要',
  error_message  TEXT            DEFAULT NULL COMMENT '错误信息（status=error 时）',
  stop_requested_at DATETIME     DEFAULT NULL COMMENT '用户发起停止请求的时间（R-07：进入 stop 即写）',
  stop_confirmed_at DATETIME     DEFAULT NULL COMMENT 'Python 确认停止的时间（R-07：仅成功确认后写，不伪造）',
  stop_error     VARCHAR(255)    DEFAULT NULL COMMENT '停止失败原因（R-07：best-effort；成功时 NULL）',
  retry_count    INT             NOT NULL DEFAULT 0 COMMENT '重试次数',
  pinned         TINYINT         NOT NULL DEFAULT 0 COMMENT '是否置顶：0-否 1-是（侧边栏任务管理）',
  is_deleted     TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除标记：0-正常 1-已删除（列表过滤，数据保留）',
  parent_task_id BIGINT UNSIGNED DEFAULT NULL COMMENT '父任务ID，外键→tasks.id（Auto 模式拆解时）',
  started_at     DATETIME        DEFAULT NULL COMMENT '开始执行时间',
  completed_at   DATETIME        DEFAULT NULL COMMENT '完成/取消时间',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_tasks_session (session_id, created_at),
  KEY idx_tasks_user_id_agent_id (user_id, agent_id),
  KEY idx_tasks_user_id_status (user_id, status),
  KEY idx_tasks_parent_task_id (parent_task_id),
  KEY idx_tasks_user_deleted_pinned (user_id, is_deleted, pinned, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务记录表';

-- ----------------------------------------------------------------------------
-- 8. task_steps — 任务执行步骤表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS task_steps;
CREATE TABLE task_steps (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '步骤ID，主键',
  task_id       BIGINT UNSIGNED NOT NULL COMMENT '所属任务ID，外键→tasks.id',
  run_id        VARCHAR(36)     DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id；R-07 引入）；NULL=历史/legacy 行（不伪造）',
  parent_step_id BIGINT UNSIGNED DEFAULT NULL COMMENT '父步骤ID（分层/嵌套；NULL 为顶层，P2.7 引入）',
  step_order    INT             NOT NULL COMMENT '步骤序号（从 1 开始）',
  description   VARCHAR(500)    NOT NULL COMMENT '步骤描述（Agent 规划生成）',
  step_type     VARCHAR(32)     NOT NULL DEFAULT 'action' COMMENT '步骤类型：search/action/subaction/deadend/running/finish（对齐 thinking-chain-spec §12.2，P2.7 引入）',
  tool_used     VARCHAR(50)     DEFAULT NULL COMMENT '使用的工具：file_search/web_search/shell_exec 等',
  input_params  JSON            DEFAULT NULL COMMENT '工具输入参数',
  output_result TEXT            DEFAULT NULL COMMENT '执行结果',
  tags          JSON            DEFAULT NULL COMMENT '步骤标签（文件/来源，如 [{"icon":"ts","label":"router.ts"}]，P2.7 引入）',
  status        VARCHAR(20)     NOT NULL DEFAULT 'pending' COMMENT '步骤状态：pending/executing/done/error/skipped',
  duration_ms   INT             DEFAULT NULL COMMENT '执行耗时（毫秒）',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  started_at    DATETIME        DEFAULT NULL COMMENT '开始执行时间',
  completed_at  DATETIME        DEFAULT NULL COMMENT '完成时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_steps_run_order (task_id, run_id, step_order),
  KEY idx_task_steps_task_id_parent (task_id, parent_step_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务执行步骤表（R-07：唯一键按 run 维度，重试不覆盖历史）';

-- ----------------------------------------------------------------------------
-- 8.1 task_plan_steps — 计划步骤执行对账表（R-02）
--     Python 执行期按 run best-effort 写入；Java 只在任务详情读取。
--     extra = 计划外的实际步骤（尽力匹配，不伪造 done）。
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS task_plan_steps;
CREATE TABLE task_plan_steps (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '对账行ID，主键',
  task_id             BIGINT UNSIGNED NOT NULL COMMENT '所属任务ID，外键→tasks.id',
  run_id              VARCHAR(36)     DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id）；NULL=无 run 的历史/异常写入',
  step_order          INT             NOT NULL COMMENT '计划内步骤序号（从 1 开始；extra 行沿用实际步骤序号）',
  description         VARCHAR(500)    NOT NULL COMMENT '步骤描述（计划原文；extra 行为实际步骤描述）',
  tool                VARCHAR(50)     DEFAULT NULL COMMENT '计划/实际使用的工具代码；none=不需要工具',
  status              VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT '对账状态：pending/done/skipped/failed/extra',
  evidence_step_order INT             DEFAULT NULL COMMENT '对应的 task_steps.step_order（尽力匹配；未匹配为 NULL）',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_plan_steps_run_order (task_id, run_id, step_order),
  KEY idx_task_plan_steps_task_updated (task_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='计划步骤执行对账表（R-02；Java 只读，Python 写入）';

-- ----------------------------------------------------------------------------
-- 9. task_snapshots — 任务快照表（P1 复原功能，P0 仅预留结构）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS task_snapshots;
CREATE TABLE task_snapshots (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '快照ID，主键',
  task_id       BIGINT UNSIGNED NOT NULL COMMENT '所属任务ID，外键→tasks.id',
  step_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '在哪个步骤后创建快照，外键→task_steps.id',
  snapshot_data JSON            NOT NULL COMMENT '快照内容：Agent 状态、记忆上下文、文件变更列表',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_task_snapshots_task_id (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务快照表（复原用）';

-- ----------------------------------------------------------------------------
-- 10. conversation_logs — 对话日志表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS conversation_logs;
CREATE TABLE conversation_logs (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '日志ID，主键',
  user_id     BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  agent_id    BIGINT UNSIGNED NOT NULL COMMENT '对话 Agent ID，外键→agent_configs.id',
  task_id     BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID，外键→tasks.id（纯聊天类型可为空）',
  session_id  VARCHAR(64)     DEFAULT NULL COMMENT '会话标识，与 tasks.session_id 同值；新写入必须非空（P4.5）',
  role        VARCHAR(20)     NOT NULL COMMENT '角色：user/assistant/system/tool',
  content     TEXT            NOT NULL COMMENT '消息内容',
  token_count INT             DEFAULT NULL COMMENT 'Token 数量（用于统计）',
  metadata    JSON            DEFAULT NULL COMMENT '附加信息：{tool_name, tool_input, tool_output, latency_ms}',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_conversation_logs_agent_id_task_id_created_at (agent_id, task_id, created_at),
  KEY idx_conversation_logs_session_id (session_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='对话日志表';


-- ============================================================================
-- 四、业务域表（续）：outputs / notifications
--     依赖 agent_configs 与 tasks，故置于其后创建。
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 11. outputs — 产出文件表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS outputs;
CREATE TABLE outputs (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '产出ID，主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  agent_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '来源 Agent ID，外键→agent_configs.id（Agent 软删时置 NULL 以保留产出记录）',
  task_id         BIGINT UNSIGNED DEFAULT NULL COMMENT '来源任务ID，外键→tasks.id',
  file_name       VARCHAR(200)    NOT NULL COMMENT '文件名',
  file_type       VARCHAR(20)     NOT NULL COMMENT '文件类型：pdf/word/excel/txt/md/csv/json/image',
  file_path       VARCHAR(500)    NOT NULL COMMENT '本地存储路径',
  file_size       BIGINT          DEFAULT NULL COMMENT '文件大小（字节）',
  run_id          CHAR(36)        DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id，须属于该 task_id）；NULL=未知来源（D1-2）',
  step_order      INT             DEFAULT NULL COMMENT '产生该产物的步骤序号（与 task_steps.step_order 同口径）；NULL=未知（D1-2）',
  source_tool     VARCHAR(64)     DEFAULT NULL COMMENT '产生该产物的工具（file_write/office_docx_write/office_xlsx_write）；NULL=未知（D1-2）',
  cloud_url       VARCHAR(500)    DEFAULT NULL COMMENT '云端 URL（P2 阶段启用）',
  is_cloud_synced TINYINT         NOT NULL DEFAULT 0 COMMENT '云端同步标记：1=已同步云端 0=仅本地',
  tags            JSON            DEFAULT NULL COMMENT '自定义标签数组，如 ["报告","财务"]',
  is_deleted      TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除标记：1=已删除 0=正常',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_outputs_user_id_agent_id_is_deleted (user_id, agent_id, is_deleted)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='产出文件表';
-- 注：outputs.task_id 的查询索引由外键 fk_outputs_task_id（下方 ALTER）自动创建
--     （索引名 fk_outputs_task_id，首列 task_id），R-07 复核后不重复新增。

-- ----------------------------------------------------------------------------
-- 12. notifications — 消息通知表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS notifications;
CREATE TABLE notifications (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '通知ID，主键',
  user_id    BIGINT UNSIGNED NOT NULL COMMENT '接收用户ID，外键→users.id',
  type       VARCHAR(20)     NOT NULL COMMENT '通知类型：agent_error/task_done/system_update/waiting_input',
  title      VARCHAR(200)    NOT NULL COMMENT '通知标题',
  content    TEXT            NOT NULL COMMENT '通知内容',
  agent_id   BIGINT UNSIGNED DEFAULT NULL COMMENT '关联 Agent ID，外键→agent_configs.id（可选）',
  task_id    BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID，外键→tasks.id（可选）',
  is_read    TINYINT         NOT NULL DEFAULT 0 COMMENT '阅读标记：0=未读 1=已读',
  read_at    DATETIME        DEFAULT NULL COMMENT '阅读时间',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_notifications_user_id_is_read_created_at (user_id, is_read, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='消息通知表';


-- ============================================================================
-- 五、记忆域表（global_memories / agent_memories / memory_vectors）
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 13. global_memories — 全局长期记忆表（共享 + 长期；本表不含 agent_id）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS global_memories;
CREATE TABLE global_memories (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记忆ID，主键',
  user_id    BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  category   VARCHAR(30)     NOT NULL COMMENT '记忆分类：preference/personal_info/habit/special_memory',
  content    TEXT            NOT NULL COMMENT '记忆内容',
  source     VARCHAR(20)     NOT NULL DEFAULT 'manual' COMMENT '来源：manual=手动添加 / ai_extracted=AI 提取',
  review_status VARCHAR(16)  NOT NULL DEFAULT 'approved' COMMENT '审核状态：pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝（R-09；旧行默认 approved）',
  approved_by BIGINT         DEFAULT NULL COMMENT '审核人用户ID（R-09；逻辑关联 users.id，不设物理外键；旧行为 NULL）',
  approved_at DATETIME       DEFAULT NULL COMMENT '审核通过时间（R-09；仅 approve 写，reject 保持 NULL）',
  vector_id  VARCHAR(100)    DEFAULT NULL COMMENT 'ChromaDB 中对应的向量ID（P3 阶段填充）',
  is_deleted TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除标记（仅用户可手动删除，AI 不可删）',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_global_memories_user_id_is_deleted (user_id, is_deleted),
  KEY idx_global_memories_user_review_status (user_id, review_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='全局长期记忆表（共享+长期）';

-- ----------------------------------------------------------------------------
-- 14. agent_memories — 私有长期记忆表（私有 + 长期；Python 直连读写）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS agent_memories;
CREATE TABLE agent_memories (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记忆ID，主键',
  user_id     BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  agent_id    BIGINT UNSIGNED NOT NULL COMMENT '所属 Agent ID，外键→agent_configs.id',
  category    VARCHAR(30)     NOT NULL COMMENT '记忆分类：task_preference/experience/user_interaction_pattern',
  content     TEXT            NOT NULL COMMENT '记忆内容',
  source      VARCHAR(20)     NOT NULL DEFAULT 'ai_auto' COMMENT '来源：ai_auto=AI 自动提取',
  vector_id   VARCHAR(100)    DEFAULT NULL COMMENT 'ChromaDB 中对应的向量ID',
  expiry_type VARCHAR(20)     NOT NULL DEFAULT 'permanent' COMMENT '过期策略：permanent/temporary（AI 可清理 temporary）',
  is_deleted  TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除标记',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_memories_agent_id_is_deleted (agent_id, is_deleted)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='私有长期记忆表（私有+长期）';

-- ----------------------------------------------------------------------------
-- 15. memory_vectors — 向量记忆索引表（MySQL 侧元数据，ChromaDB 存向量本体）
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS memory_vectors;
CREATE TABLE memory_vectors (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '索引ID，主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  memory_type     VARCHAR(20)     NOT NULL COMMENT '记忆类型：global_memory/agent_memory/conversation_summary',
  source_id       BIGINT UNSIGNED NOT NULL COMMENT '来源记录ID（global_memories.id 或 agent_memories.id），逻辑关联，不设物理外键',
  agent_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '关联 Agent ID，外键→agent_configs.id（memory_type=agent_memory 时填充）',
  chroma_id       VARCHAR(100)    NOT NULL COMMENT 'ChromaDB 中的唯一向量ID',
  collection_name VARCHAR(200)    NOT NULL COMMENT 'ChromaDB collection 名称：共享 user_{user_id}_global / 私有 user_{user_id}_agent_{agent_id}（记忆类型靠 metadata memory_type 区分）',
  embedding_model VARCHAR(50)     NOT NULL COMMENT '嵌入模型名（P3 走百炼云端，具体型号与维度见 P3落地设计 L1-P3-5）',
  content_preview VARCHAR(200)    DEFAULT NULL COMMENT '内容预览（前 200 字符）',
  source_version  INT             NOT NULL DEFAULT 0 COMMENT '来源记忆版本（同步幂等与防陈旧覆盖）',
  is_deleted      TINYINT         NOT NULL DEFAULT 0 COMMENT 'ChromaDB 中是否已删除标记：1=已删除 0=有效',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_vectors_chroma_id (chroma_id),
  KEY idx_memory_vectors_user_id_memory_type (user_id, memory_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='向量记忆索引表（ChromaDB元数据映射）';

-- ----------------------------------------------------------------------------
-- 15.1 memory_vector_sync — 共享记忆向量同步箱（CLC-R1 / R1-A；只存坐标不存正文）
-- ----------------------------------------------------------------------------
--   字段与 doc/电子规划/ag/design/CLC-R1-升级修复/01-记忆生命周期一致性.md §4.1 逐项一致。
--   写权归属：Java（审核/修改/拒绝/删除与入箱同一 MySQL 事务）；Python 不直连本表。
--   同步箱只保存 ID/动作/版本/调度信息，正文发送时从 global_memories 权威表读取。
--   唯一键 uk_memory_vector_sync 保证同一 (user_id, memory_id, action, content_version)
--   重复入箱幂等；索引 idx_memory_vector_sync_due 供 worker 扫描到期行。
DROP TABLE IF EXISTS memory_vector_sync;
CREATE TABLE memory_vector_sync (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id          BIGINT UNSIGNED NOT NULL,
  memory_id        BIGINT UNSIGNED NOT NULL,
  action           VARCHAR(16) NOT NULL COMMENT 'upsert/delete',
  content_version  INT NOT NULL COMMENT 'global_memories.version 快照',
  status           VARCHAR(16) NOT NULL DEFAULT 'pending'
                   COMMENT 'pending/inflight/done/dead',
  attempts         INT NOT NULL DEFAULT 0,
  next_attempt_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_error_code  VARCHAR(64) DEFAULT NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_vector_sync (user_id, memory_id, action, content_version),
  KEY idx_memory_vector_sync_due (status, next_attempt_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='共享记忆向量同步箱（只存坐标，不存正文）';

-- CLC-R1 W0-A 增量合计：新增 1 张表（memory_vector_sync）、memory_vectors +1 列
--   （source_version）；W0-A 后共 46 张表（45 + 1）。
--   迁移脚本见 database/migrations/2026-12-02_memory_vector_sync.sql
--   （回滚脚本同目录 2026-12-02_memory_vector_sync_rollback.sql）。
-- CLC-R1 W0-B 追加 task_handoffs 后，schema.sql 共 47 张表（46 + 1）。


-- ============================================================================
-- 六、系统域表（system_logs，已合并原「操作日志」能力）
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 16. system_logs — 系统日志表
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS system_logs;
CREATE TABLE system_logs (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '日志ID，主键',
  user_id     BIGINT UNSIGNED DEFAULT NULL COMMENT '关联用户ID，外键→users.id（系统级日志可为空）',
  level       VARCHAR(10)     NOT NULL COMMENT '日志级别：DEBUG/INFO/WARN/ERROR/FATAL',
  module      VARCHAR(50)     NOT NULL COMMENT '模块：springboot/fastapi/agent/mqtt/sandbox',
  message     TEXT            NOT NULL COMMENT '日志内容',
  stack_trace TEXT            DEFAULT NULL COMMENT '异常堆栈（ERROR 级别时填充）',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_system_logs_level_created_at (level, created_at),
  KEY idx_system_logs_user_id_created_at (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='系统日志表';


-- ============================================================================
-- 七、外键约束（全部建表完成后统一添加，避免建表顺序依赖）
-- ============================================================================
SET FOREIGN_KEY_CHECKS = 1;

-- 业务域
ALTER TABLE verification_codes
  ADD CONSTRAINT fk_verification_codes_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE api_keys
  ADD CONSTRAINT fk_api_keys_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE user_settings
  ADD CONSTRAINT fk_user_settings_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- Agent 配置域
ALTER TABLE agent_configs
  ADD CONSTRAINT fk_agent_configs_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE agent_configs
  ADD CONSTRAINT fk_agent_configs_api_key_id FOREIGN KEY (api_key_id) REFERENCES api_keys (id) ON DELETE RESTRICT;

ALTER TABLE agent_skills
  ADD CONSTRAINT fk_agent_skills_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;

ALTER TABLE agent_skills
  ADD CONSTRAINT fk_agent_skills_skill_id FOREIGN KEY (skill_id) REFERENCES skills (id) ON DELETE CASCADE;

-- Agent 运行域
ALTER TABLE tasks
  ADD CONSTRAINT fk_tasks_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE tasks
  ADD CONSTRAINT fk_tasks_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE RESTRICT;

ALTER TABLE tasks
  ADD CONSTRAINT fk_tasks_parent_task_id FOREIGN KEY (parent_task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE task_steps
  ADD CONSTRAINT fk_task_steps_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE;

ALTER TABLE task_snapshots
  ADD CONSTRAINT fk_task_snapshots_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE;

ALTER TABLE task_snapshots
  ADD CONSTRAINT fk_task_snapshots_step_id FOREIGN KEY (step_id) REFERENCES task_steps (id) ON DELETE SET NULL;

ALTER TABLE conversation_logs
  ADD CONSTRAINT fk_conversation_logs_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE conversation_logs
  ADD CONSTRAINT fk_conversation_logs_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE RESTRICT;

ALTER TABLE conversation_logs
  ADD CONSTRAINT fk_conversation_logs_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

-- 业务域（续）
ALTER TABLE outputs
  ADD CONSTRAINT fk_outputs_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE outputs
  ADD CONSTRAINT fk_outputs_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;

ALTER TABLE outputs
  ADD CONSTRAINT fk_outputs_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE notifications
  ADD CONSTRAINT fk_notifications_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE notifications
  ADD CONSTRAINT fk_notifications_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;

ALTER TABLE notifications
  ADD CONSTRAINT fk_notifications_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

-- 记忆域
ALTER TABLE global_memories
  ADD CONSTRAINT fk_global_memories_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE agent_memories
  ADD CONSTRAINT fk_agent_memories_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE agent_memories
  ADD CONSTRAINT fk_agent_memories_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;

ALTER TABLE memory_vectors
  ADD CONSTRAINT fk_memory_vectors_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE memory_vectors
  ADD CONSTRAINT fk_memory_vectors_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;

-- 系统域
ALTER TABLE system_logs
  ADD CONSTRAINT fk_system_logs_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL;


-- ============================================================================
-- 八、M1 增量（多 Agent 最小闭环 · 契约与 Schema 闸门）
--     原则：只增不改、向后兼容；全部新增列可空或有默认值，老数据可读。
--     用途：注册表能力契约 / 消息审计 / 结构化工作报告 / 成本统计 / 记忆元数据与 ACL。
-- ============================================================================

-- 8.0 workspaces — 工作区表（多工作区隔离的最小实现）
DROP TABLE IF EXISTS workspaces;
CREATE TABLE workspaces (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '工作区ID，主键',
  user_id     BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  name        VARCHAR(50)     NOT NULL COMMENT '工作区名称（同一用户下唯一）',
  description VARCHAR(255)    DEFAULT NULL COMMENT '工作区描述',
  is_deleted  TINYINT         NOT NULL DEFAULT 0 COMMENT '删除标记：1=已删除（软删除）',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_workspaces_user_name (user_id, name),
  KEY idx_workspaces_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工作区表（多工作区隔离）';

-- 8.1 agent_configs 增列（能力契约 · 注册表）
ALTER TABLE agent_configs
  ADD COLUMN workspace_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（M1 单工作区，暂可空，无物理外键）',
  ADD COLUMN capability_contract JSON            DEFAULT NULL COMMENT '能力契约：输入/输出 JSON Schema（用于跨 Agent 分发与结果校验）',
  ADD COLUMN capability_tags     JSON            DEFAULT NULL COMMENT '能力标签数组（候选 Agent 粗筛用，避免每次通信读全量角色提示词）',
  ADD COLUMN info_types          JSON            DEFAULT NULL COMMENT '可提供的信息类型数组（候选筛选用）',
  ADD COLUMN comm_permissions    JSON            DEFAULT NULL COMMENT '通信权限策略（JSON：可向谁请求/可被谁请求/信息范围）';

-- 8.2 tasks 增列（角色提示词 / 任务提示词分离）
ALTER TABLE tasks
  ADD COLUMN task_prompt TEXT DEFAULT NULL COMMENT '任务提示词：本次任务、输入资料、执行要求与交付标准；角色提示词见 agent_configs.system_prompt';

-- 8.3 agent_messages — Agent 间通信审计表（Python 经回调落库；Java 只读）
DROP TABLE IF EXISTS agent_messages;
CREATE TABLE agent_messages (
  id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '消息ID，主键',
  workspace_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（无物理外键）',
  sender_agent_id     BIGINT UNSIGNED NOT NULL COMMENT '发送方 Agent ID，外键→agent_configs.id',
  recipient_agent_id  BIGINT UNSIGNED DEFAULT NULL COMMENT '接收方 Agent ID（未定/广播可空），外键→agent_configs.id',
  message_type        VARCHAR(30)     NOT NULL COMMENT '消息类型：info_request/info_response/task_delegate/task_accept/task_reject/progress_report/completion_report/event_notify/error_timeout',
  task_id             BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID，外键→tasks.id',
  request_id          VARCHAR(64)     DEFAULT NULL COMMENT '关联请求ID（响应关联其请求）',
  dedup_key           CHAR(64)        DEFAULT NULL COMMENT '去重键（workspace+task+requester+recipient+type+参数摘要 的 SHA-256）',
  purpose             VARCHAR(200)    DEFAULT NULL COMMENT '请求目的（无明确目的不得进入通信流程）',
  info_scope          JSON            DEFAULT NULL COMMENT '所需信息范围（结构化）',
  body                JSON            DEFAULT NULL COMMENT '消息正文/结构化数据（已按能力契约 Schema 校验）',
  status              VARCHAR(20)     NOT NULL DEFAULT 'pending' COMMENT '状态：pending/approved/rejected/forwarded/answered/timeout/error',
  priority            TINYINT         NOT NULL DEFAULT 0 COMMENT '优先级：0=普通 1=高',
  token_budget        INT             DEFAULT NULL COMMENT '单次响应最大 Token 预算（循环与失控兜底）',
  created_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_messages_task_created (task_id, created_at),
  KEY idx_agent_messages_sender_created (sender_agent_id, created_at),
  KEY idx_agent_messages_recipient (recipient_agent_id),
  KEY idx_agent_messages_dedup_key (dedup_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent 间通信审计表（M1 引入）';

-- 8.4 work_reports — 结构化工作报告表（业务 Agent→管理者）
DROP TABLE IF EXISTS work_reports;
CREATE TABLE work_reports (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '报告ID，主键',
  workspace_id    BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（无物理外键）',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '提交报告的 Agent ID，外键→agent_configs.id',
  task_id         BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID，外键→tasks.id',
  status          VARCHAR(20)     NOT NULL COMMENT '任务状态：done/error/waiting_input/...',
  summary         TEXT            DEFAULT NULL COMMENT '工作摘要',
  deliverables    JSON            DEFAULT NULL COMMENT '交付物列表',
  conclusions     JSON            DEFAULT NULL COMMENT '关键结论（含来源，避免仅凭雷同即认定正确）',
  evidence        JSON            DEFAULT NULL COMMENT '证据/来源',
  open_issues     JSON            DEFAULT NULL COMMENT '未解决的问题',
  blockers        TEXT            DEFAULT NULL COMMENT '阻塞原因',
  follow_ups      TEXT            DEFAULT NULL COMMENT '后续建议',
  info_updated_at DATETIME        DEFAULT NULL COMMENT '信息更新时间',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_work_reports_task (task_id),
  KEY idx_work_reports_agent_created (agent_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='结构化工作报告表（M1 引入）';

-- 8.5 llm_usage — 成本与执行效率统计表
DROP TABLE IF EXISTS llm_usage;
CREATE TABLE llm_usage (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '统计ID，主键',
  workspace_id  BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（无物理外键）',
  user_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联用户ID，外键→users.id',
  agent_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '关联 Agent ID，外键→agent_configs.id',
  task_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID，外键→tasks.id',
  run_id        VARCHAR(36)     DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id；R-07）；NULL=未知/系统级',
  prefix_hash   CHAR(64)        DEFAULT NULL COMMENT '请求稳定前缀 SHA-256（P0.3 A/B；NULL=未采集，不得伪造）',
  model_name    VARCHAR(100)    NOT NULL COMMENT '模型名（如 qwen-plus；对齐 models.model_name 上限 100）',
  input_tokens  INT             DEFAULT NULL COMMENT '输入 Token',
  output_tokens INT             DEFAULT NULL COMMENT '输出 Token',
  llm_calls     INT             NOT NULL DEFAULT 0 COMMENT 'LLM 调用次数',
  comm_requests INT             NOT NULL DEFAULT 0 COMMENT '通信请求次数',
  cache_hits    INT             NOT NULL DEFAULT 0 COMMENT '缓存命中次数（旧口径，保留兼容；R-07 起不再作为 provider prompt cache 计量）',
  cached_input_tokens INT       DEFAULT NULL COMMENT '供应商 prompt cache 命中输入 token（R-07；NULL=未上报，不得写 0）',
  cache_creation_input_tokens INT DEFAULT NULL COMMENT '供应商 prompt cache 写入输入 token（R-07；NULL=未上报）',
  cache_report_status VARCHAR(16) DEFAULT NULL COMMENT '缓存上报状态：reported/not_reported/unsupported（R-07）；NULL=未知',
  tool_cache_hits INT           DEFAULT NULL COMMENT '工具结果缓存命中次数（R-07 预留，H4 启用）；NULL=未采集',
  wait_ms       INT             DEFAULT NULL COMMENT '请求等待时间（毫秒）',
  duration_ms   INT             DEFAULT NULL COMMENT '任务/调用耗时（毫秒）',
  success       TINYINT         NOT NULL DEFAULT 1 COMMENT '是否成功：1=成功 0=失败',
  fail_reason   VARCHAR(200)    DEFAULT NULL COMMENT '失败原因',
  is_estimated  TINYINT         NOT NULL DEFAULT 0 COMMENT '1=模型未提供 usage，本行数值为估算值（不得伪装成实测）',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_llm_usage_task (task_id),
  KEY idx_llm_usage_agent_created (agent_id, created_at),
  KEY idx_llm_usage_user_created (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='LLM/通信/缓存成本统计表（M1 引入）';

-- 8.6 记忆增列（元数据 + 版本 + 字段级 ACL）
ALTER TABLE global_memories
  ADD COLUMN workspace_id BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（无物理外键）',
  ADD COLUMN version      INT             NOT NULL DEFAULT 1 COMMENT '版本号（乐观并发控制：更新须带 WHERE version=?)',
  ADD COLUMN confidence   VARCHAR(16)     DEFAULT NULL COMMENT '可信度：low/medium/high（不凭 Agent 自报即认定正确）',
  ADD COLUMN verified     TINYINT         NOT NULL DEFAULT 0 COMMENT '是否已验证：1=已由程序/用户验证',
  ADD COLUMN valid_until  DATETIME        DEFAULT NULL COMMENT '失效时间（过期即不再复用，需重新获取）',
  ADD COLUMN acl          JSON            DEFAULT NULL COMMENT '条目+字段级可见范围（ACL 策略）';

ALTER TABLE agent_memories
  ADD COLUMN workspace_id BIGINT UNSIGNED DEFAULT NULL COMMENT '工作区ID（无物理外键）',
  ADD COLUMN version      INT             NOT NULL DEFAULT 1 COMMENT '版本号（乐观并发控制）',
  ADD COLUMN confidence   VARCHAR(16)     DEFAULT NULL COMMENT '可信度：low/medium/high',
  ADD COLUMN verified     TINYINT         NOT NULL DEFAULT 0 COMMENT '是否已验证',
  ADD COLUMN valid_until  DATETIME        DEFAULT NULL COMMENT '失效时间',
  ADD COLUMN acl          JSON            DEFAULT NULL COMMENT '条目+字段级可见范围（ACL 策略）';

-- 8.7 M1 新表外键
ALTER TABLE workspaces
  ADD CONSTRAINT fk_workspaces_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

ALTER TABLE agent_configs
  ADD CONSTRAINT fk_agent_configs_workspace_id FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE SET NULL;

ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_sender_agent_id FOREIGN KEY (sender_agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;

ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_recipient_agent_id FOREIGN KEY (recipient_agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;

ALTER TABLE agent_messages
  ADD CONSTRAINT fk_agent_messages_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE work_reports
  ADD CONSTRAINT fk_work_reports_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE;

ALTER TABLE work_reports
  ADD CONSTRAINT fk_work_reports_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_agent_id FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE SET NULL;

ALTER TABLE llm_usage
  ADD CONSTRAINT fk_llm_usage_task_id FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL;

-- M1 增量合计：新增 4 张表（workspaces / agent_messages / work_reports / llm_usage）、
--   agent_configs +5 列、tasks +1 列、global_memories/agent_memories 各 +6 列、新外键 10 个。
--   表总数 17 → 21。


-- ============================================================================
-- 九、P2.5 增量（网页端登录 → 授权同步到本地 · 设备授权码，RFC 8628）
--     原则：只增不改、向后兼容；新增列均可空或有默认值。
--     用途：本地客户端申请设备码 → 用户在网页端登录并确认授权 → 本地轮询领取 Token。
-- ============================================================================

-- 8.8 device_authorizations — 设备授权码表
DROP TABLE IF EXISTS device_authorizations;
CREATE TABLE device_authorizations (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '授权记录ID，主键',
  device_code   CHAR(64)        NOT NULL COMMENT '设备码（长随机串，本地客户端轮询用，保密，不展示给用户）',
  user_code     VARCHAR(16)     NOT NULL COMMENT '用户码（人读短码，形如 ABCD-EFGH，展示给用户）',
  user_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '授权用户ID（未授权时为空），外键→users.id',
  client_name   VARCHAR(100)    DEFAULT NULL COMMENT '客户端名称（展示在网页端确认页）',
  status        VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT '状态：pending/approved/denied/expired/consumed',
  interval_secs INT             NOT NULL DEFAULT 5 COMMENT '客户端轮询间隔（秒）',
  expires_at    DATETIME        NOT NULL COMMENT '设备码过期时间',
  approved_at   DATETIME        DEFAULT NULL COMMENT '授权确认时间',
  consumed_at   DATETIME        DEFAULT NULL COMMENT 'Token 领取时间（领取后置 consumed，防重放）',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_device_authorizations_device_code (device_code),
  UNIQUE KEY uk_device_authorizations_user_code (user_code),
  KEY idx_device_authorizations_status_expires (status, expires_at),
  KEY idx_device_authorizations_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='设备授权码表（网页端登录授权到本地，P2.5 引入）';

-- 9.1 设备授权表外键
ALTER TABLE device_authorizations
  ADD CONSTRAINT fk_device_authorizations_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- P2.5 增量合计：新增 1 张表（device_authorizations）、新外键 1 个。
--   表总数 21 → 22。


-- ============================================================================
-- 十、P2.6 增量（任务附件文件上传）
--     原则：只增不改、向后兼容；新增列均可空或有默认值。
--     用途：用户在工作台上传附件 → Java 落盘到本地目录并登记本表 →
--           返回服务端绝对路径，供任务 attachments(type=file, path) 引用。
-- ============================================================================

-- 10.1 uploaded_files — 用户上传附件表
DROP TABLE IF EXISTS uploaded_files;
CREATE TABLE uploaded_files (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '上传文件ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '上传用户ID，外键→users.id',
  original_name VARCHAR(255)    NOT NULL COMMENT '原始文件名（用户上传时的名称，展示用）',
  stored_name   VARCHAR(255)    NOT NULL COMMENT '落盘文件名（已做路径与非法字符净化，目录内唯一）',
  file_path     VARCHAR(1024)   NOT NULL COMMENT '服务端绝对路径（供任务 attachments type=file 引用）',
  file_size     BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '文件大小（字节）',
  mime_type     VARCHAR(128)    DEFAULT NULL COMMENT 'MIME 类型',
  is_deleted    TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除标记：1=已删除',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_uploaded_files_user_created (user_id, created_at),
  KEY idx_uploaded_files_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户上传附件表（P2.6 引入）';

-- 10.2 上传附件表外键
ALTER TABLE uploaded_files
  ADD CONSTRAINT fk_uploaded_files_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- P2.6 增量合计：新增 1 张表（uploaded_files）、新外键 1 个。
--   表总数 22 → 23。


-- ============================================================================
-- 十一、P4.5 增量（会话一等实体 + 定时任务回写）
--     原则：只增不改；sessions 归 Java 写，Python 只接收 session_id。
--     scheduled_tasks 原只存在于 2026-10-24 迁移，这里原样回写，消除建库真源分裂。
-- ============================================================================

-- 11.1 sessions — 会话表（P4.5）
DROP TABLE IF EXISTS sessions;
CREATE TABLE sessions (
  session_id      VARCHAR(64)     NOT NULL COMMENT '会话标识，主键；UUID 或 legacy-<task_id>',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '会话绑定的 Agent ID（创建后不可变）',
  project_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '所属项目ID，逻辑关联 projects.id；NULL=未归档',
  workspace_path  VARCHAR(500)    NOT NULL COMMENT '会话绑定的工作区（创建后不可变）',
  title           VARCHAR(200)    NOT NULL COMMENT '会话标题（首条消息生成，可 PATCH 重命名）',
  status          VARCHAR(20)     NOT NULL DEFAULT 'active' COMMENT '会话状态：active/archived',
  pinned          TINYINT         NOT NULL DEFAULT 0 COMMENT '置顶：0-否 1-是',
  last_task_id    BIGINT UNSIGNED DEFAULT NULL COMMENT '最近一条顶层任务ID（不含子任务）',
  task_count      INT             NOT NULL DEFAULT 0 COMMENT '顶层任务数（轮次）',
  message_count   INT             NOT NULL DEFAULT 0 COMMENT '会话消息数（含子任务消息）',
  last_message_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '最近一条消息时间（列表排序）',
  is_deleted      TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0-正常 1-已删除',
  deleted_at      DATETIME        DEFAULT NULL COMMENT '软删除时间',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (session_id),
  KEY idx_sessions_user_list (user_id, is_deleted, status, pinned, last_message_at),
  KEY idx_sessions_user_agent (user_id, agent_id, is_deleted, last_message_at),
  KEY idx_sessions_project (project_id, is_deleted, status, last_message_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话表（P4.5）';

-- 11.2 scheduled_tasks — 定时任务表（原 2026-10-24 迁移，2026-11-03 回写）
--      WB-4（2026-11-23）：追加最近一次派发结果三列（可空；migrations/2026-11-23_scheduled_tasks_last_status.sql）
DROP TABLE IF EXISTS scheduled_tasks;
CREATE TABLE scheduled_tasks (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '定时任务ID，主键',
  user_id           BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  name              VARCHAR(100)    NOT NULL COMMENT '名称（如"每日产出汇总"）',
  agent_id          BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID，外键→agent_configs.id',
  input_text        TEXT            NOT NULL COMMENT '任务提示词（原样作为新任务的 input_text）',
  command_mode      VARCHAR(10)     NOT NULL DEFAULT 'goal' COMMENT '命令模式：plan/goal',
  workspace_path    VARCHAR(500)    NOT NULL COMMENT '任务工作区',
  token_budget      INT             DEFAULT NULL COMMENT '单次运行的 token 预算（NULL=不限制）',
  schedule_kind     VARCHAR(20)     NOT NULL DEFAULT 'daily' COMMENT '调度类型：daily/weekly/interval',
  schedule_hour     TINYINT         DEFAULT NULL COMMENT 'daily/weekly：小时 0-23',
  schedule_minute   TINYINT         NOT NULL DEFAULT 0 COMMENT 'daily/weekly：分钟 0-59',
  schedule_weekday  TINYINT         DEFAULT NULL COMMENT 'weekly：星期 1-7（1=周一）',
  interval_minutes  INT             DEFAULT NULL COMMENT 'interval：间隔分钟数（>=5）',
  enabled           TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：0=暂停 1=启用',
  next_run_at       DATETIME        NOT NULL COMMENT '下次运行时间（调度器按此扫描）',
  last_run_at       DATETIME        DEFAULT NULL COMMENT '上次运行时间',
  last_task_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '上次生成的任务ID',
  run_count         INT             NOT NULL DEFAULT 0 COMMENT '累计运行次数',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  last_status       VARCHAR(16)     DEFAULT NULL COMMENT '最近一次派发结果：succeeded/failed；NULL=从未派发（WB-4）',
  last_error        VARCHAR(500)    DEFAULT NULL COMMENT '最近一次派发失败原因（截断≤500字符）；成功时为NULL（WB-4）',
  last_attempt_at   DATETIME        DEFAULT NULL COMMENT '最近一次派发尝试时间；NULL=从未派发（WB-4）',
  PRIMARY KEY (id),
  KEY idx_sched_due (enabled, next_run_at),
  KEY idx_sched_user (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='定时任务表';

-- P4.5 增量合计：新增 2 张表（sessions / scheduled_tasks 回写）。
--   表总数 23 → 25。


-- ============================================================================
-- P5 增量（T0-B）：运行时基础四表 + tasks 增列
--     原则：只增不改、向后兼容（ADR D52 / D57）；新增列均可空或有默认值。
--     依据：AGENT-EXECUTION-SPEC.md §4.1-4.5；
--           迁移脚本 migrations/2026-11-12_runtime_foundation.sql。
--     说明：本节新表不建物理外键（与规格 §4.1-4.4 的 DDL 一致，一致性由 Java 事务保证）。
-- ============================================================================

-- P5.1 task_mandates — 任务授权表
DROP TABLE IF EXISTS task_mandates;
CREATE TABLE task_mandates (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '授权ID，主键',
  task_id         BIGINT UNSIGNED NOT NULL COMMENT '任务ID，外键→tasks.id，一任务一授权',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '发起人用户ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID',
  strength        VARCHAR(16)     NOT NULL DEFAULT 'explicit' COMMENT '强度：explicit（用户直接发起）/inferred（定时或 Agent 转派）',
  origin          VARCHAR(32)     NOT NULL COMMENT '来源：user/voice/schedule/agent_message/retry',
  origin_ref      VARCHAR(128)    DEFAULT NULL COMMENT '来源引用：消息ID、定时任务ID、父任务ID',
  scope_json      JSON            NOT NULL COMMENT '授权范围：{"workspace_path":"...","allowed_tools":["file_read"],"write_outputs":true}',
  policy_version  VARCHAR(64)     NOT NULL COMMENT '签发时的策略版本（scope + 工具清单的哈希）',
  issued_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  revoked_at      DATETIME        DEFAULT NULL COMMENT '撤销时间；非空即失效',
  revoked_by      BIGINT UNSIGNED DEFAULT NULL COMMENT '撤销人用户ID',
  revoke_reason   VARCHAR(200)    DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_mandates_task (task_id),
  KEY idx_task_mandates_user (user_id, issued_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务授权表（不可变；撤销只写 revoked_at）';

-- P5.2 task_runs — 任务执行实例表
DROP TABLE IF EXISTS task_runs;
CREATE TABLE task_runs (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  run_id          CHAR(36)        NOT NULL COMMENT '运行ID（UUID），跨进程唯一',
  task_id         BIGINT UNSIGNED NOT NULL COMMENT '任务ID，外键→tasks.id',
  attempt_no      INT             NOT NULL COMMENT '第几次执行，从 1 开始',
  state           VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT 'pending/running/ended',
  started_at      DATETIME        DEFAULT NULL,
  ended_at        DATETIME        DEFAULT NULL,
  ended_reason    VARCHAR(32)     DEFAULT NULL COMMENT 'completed/error/cancelled/restarted/revoked/superseded',
  report_status   VARCHAR(20)     DEFAULT NULL COMMENT 'run 的最后一次报告状态',
  report_summary  TEXT            DEFAULT NULL,
  report_at       DATETIME        DEFAULT NULL,
  heartbeat_at    DATETIME        DEFAULT NULL COMMENT 'Python 心跳；超过 90 秒视为失联',
  host            VARCHAR(100)    DEFAULT NULL COMMENT '执行主机名',
  -- K2-TRIGGER（2026-11-29，additive）：自主任务可追溯；不改状态机，非自主任务为 NULL。
  goal_id         BIGINT UNSIGNED DEFAULT NULL COMMENT '自主任务来源目标ID（逻辑关联 agent_goals.id；NULL=非自主任务）',
  trigger_type    VARCHAR(32)     DEFAULT NULL COMMENT '触发类型（autonomy=调度器自主创建；NULL=非自主任务）',
  autonomy_level  VARCHAR(8)      DEFAULT NULL COMMENT '创建时目标自治等级快照（L0-L3；NULL=未知）',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_runs_run (run_id),
  UNIQUE KEY uk_task_runs_attempt (task_id, attempt_no),
  KEY idx_task_runs_state (state, heartbeat_at),
  KEY idx_task_runs_goal (goal_id, ended_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务执行实例表（运行态唯一真源）';

-- P5.3 task_events — 任务审计事件表（只追加，不修改；WB-3 起兼作 canonical 事件日志）
--   WB-3b（AG-6，WB-3a D1-D9 签字）additive 升级：新增 canonical envelope 列，
--   既有列（id/task_id/run_id/event_type/payload/actor/created_at）类型与语义零改动；
--   旧 INSERT 只写原有 5 列仍可工作（新列可空/有默认）；不做历史回填、不分区；
--   legacy 行 schema_version=0 且 event_id/stream_id/stream_seq 为 NULL，不进入 canonical 分页。
DROP TABLE IF EXISTS task_events;
CREATE TABLE task_events (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id        BIGINT UNSIGNED NOT NULL,
  run_id         CHAR(36)        DEFAULT NULL,
  event_type     VARCHAR(32)     NOT NULL COMMENT 'created/queued/dispatched/run_started/reported/run_ended/report_rejected/mandate_revoked/mandate_reissued/revoked_converged/slot_reclaimed/task_step_started/task_step_finished/message_user_submitted/message_assistant_committed/plan_requested/plan_confirmed/tool_result_recorded/artifact_created/notification_sent/cost_summarized/permission_requested/permission_decided/clarify_requested/clarify_resumed/clarify_degraded/steer_*/verification_result/completion_decided/checkpoint_*/error_raised/run_restarted/run_recovered',
  payload        JSON            DEFAULT NULL,
  actor          VARCHAR(32)     NOT NULL COMMENT 'user/system/python/java/agent/scheduler/watchdog',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  event_id       VARCHAR(64)     DEFAULT NULL COMMENT '幂等键：evt-<sha256前32hex>；legacy/无稳定键的事件为 NULL',
  stream_id      VARCHAR(96)     DEFAULT NULL COMMENT '事件流：session:{session_id} / task:{task_id}',
  stream_seq     BIGINT          DEFAULT NULL COMMENT 'Java ingest 在事务内分配的 per-stream 单调序',
  session_id     VARCHAR(64)     DEFAULT NULL COMMENT '会话 ID（Java 反查 tasks，不采信回调自报）；legacy 为 NULL',
  user_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '归属用户（Java 反查，不采信回调自报）',
  agent_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '执行 Agent（Java 反查）',
  correlation_id VARCHAR(64)     DEFAULT NULL COMMENT '关联 ID：run_id/request_id/card_id/client_message_id',
  schema_version SMALLINT        NOT NULL DEFAULT 0 COMMENT '0=legacy/旧 INSERT；1=canonical v1（Java 显式写）',
  occurred_at    DATETIME(3)     DEFAULT NULL COMMENT '产生方时间；排序一律用 stream_seq',
  PRIMARY KEY (id),
  KEY idx_task_events_task (task_id, created_at),
  UNIQUE KEY uk_task_events_event_id (event_id),
  UNIQUE KEY uk_task_events_stream_seq (stream_id, stream_seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务审计事件表（只追加，不修改；WB-3 canonical 事件日志）';

-- WB-3b task_event_streams — 事件流序号分配器（不是日志；只做 per-stream seq）
--   写入算法（Java EventStore，单事务）：SELECT ... FOR UPDATE 取 next_seq →
--   不存在则 INSERT(next_seq=1) 并取 1（重复键竞态重读）→ next_seq+1 写事件。
DROP TABLE IF EXISTS task_event_streams;
CREATE TABLE task_event_streams (
  stream_id  VARCHAR(96) NOT NULL COMMENT '事件流：session:{session_id} / task:{task_id}',
  next_seq   BIGINT      NOT NULL DEFAULT 0 COMMENT '已分配的最大 seq；下一个事件取 next_seq+1',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (stream_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='事件流序号分配器（非日志）';

-- P5.4 callback_dedup — 回调幂等表（插入成功才处理业务）
--   claim 语义：INSERT INTO callback_dedup(op, request_id, task_id) VALUES(...)；
--   插入成功=首次处理；捕获 DuplicateKeyException（ERROR 1062）=重复，直接返回，不先查后写。
DROP TABLE IF EXISTS callback_dedup;
CREATE TABLE callback_dedup (
  op          VARCHAR(32)  NOT NULL COMMENT '回调操作：task_status/task_step/conversation/...',
  request_id  CHAR(36)     NOT NULL COMMENT 'Python 生成的幂等键',
  task_id     BIGINT UNSIGNED DEFAULT NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (op, request_id),
  KEY idx_callback_dedup_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='回调幂等表（插入成功才处理业务）';

-- P5.5 tasks 增列（创建幂等键 + 来源 + 授权 + 当前运行）
--   idempotency_key 可空：MySQL 唯一索引对 NULL 不冲突，存量/未提供键的 INSERT 行为不变。
ALTER TABLE tasks
  ADD COLUMN idempotency_key VARCHAR(64) DEFAULT NULL COMMENT '创建幂等键（输入哈希，无时间片；ADR D57）' AFTER input_type,
  ADD COLUMN origin VARCHAR(32) NOT NULL DEFAULT 'user' COMMENT '来源：user/voice/schedule/agent_message/retry' AFTER idempotency_key,
  ADD COLUMN mandate_id BIGINT UNSIGNED DEFAULT NULL COMMENT '关联授权ID' AFTER origin,
  ADD COLUMN current_run_id CHAR(36) DEFAULT NULL COMMENT '当前运行ID' AFTER mandate_id,
  ADD UNIQUE KEY uk_tasks_idempotency (user_id, agent_id, idempotency_key);

-- P5.6 task_slots / task_slot_scopes — 多实例并发槽（P5/B10，DB 行级许可）
--   task_slots 以 task_id 为主键承载「任务 -> 实例」租约；task_slot_scopes 的 global 行
--   作为跨实例串行化锚点，保证 INSERT + COUNT 校验在上限内原子完成（避免 RR 写偏斜超卖）。
DROP TABLE IF EXISTS task_slots;
CREATE TABLE task_slots (
  task_id      BIGINT UNSIGNED NOT NULL COMMENT '任务ID（一个任务最多持 1 槽）',
  user_id      BIGINT UNSIGNED NOT NULL COMMENT '占槽用户ID（单用户上限统计口径）',
  instance_id  VARCHAR(64)     NOT NULL COMMENT '持有槽的 Java 实例标识',
  acquired_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '占槽时间',
  heartbeat_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '实例心跳；超过 TTL 且无 active run 视为孤儿',
  PRIMARY KEY (task_id),
  KEY idx_task_slots_user (user_id),
  KEY idx_task_slots_instance (instance_id),
  KEY idx_task_slots_heartbeat (heartbeat_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务并发槽（多实例 DB 行级许可）';

DROP TABLE IF EXISTS task_slot_scopes;
CREATE TABLE task_slot_scopes (
  scope_key  VARCHAR(32) NOT NULL COMMENT '串行化作用域：当前仅 global',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (scope_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='并发槽计数串行化锚点';

INSERT INTO task_slot_scopes (scope_key) VALUES ('global');

-- P5 增量合计：新增 6 张表（task_mandates / task_runs / task_events / callback_dedup /
--   task_slots / task_slot_scopes）、tasks +4 列 +1 个唯一索引；新增后 schema.sql 共 31 张表
--   （第十二节表清单为 P4.5 时点快照，本次不回改）。

-- ============================================================================
-- 十一(P6).1 tool_result_events — 工具结果账本（P6/A1，只追加，不修改）
-- ============================================================================
--   为什么需要这张表：P6/C1 的折叠【只作用于喂给模型的那一份】，折叠后的中段是
--   不可逆丢弃；CLC 负债闭环要求「压缩即负债、负债可偿还」，偿还的前提是原文另有归属。
--   C1 落地时已披露：task_steps.output_result 只存 result.message（摘要），正文从未入账，
--   且该字段被前端 ToolCallCard 直接渲染、同时承担「成功结果」与「失败原因」两种语义，
--   不能改造成正文容器。故本表独立承载原文。
--
--   与 task_steps 的分工（刻意保留两套语义，不做合并）：
--     - task_steps：步骤视图，允许同一 (task_id, run_id, step_order) 被后续上报原地更新
--       （R-07 起带 run 维度；历史行 run_id=NULL 不参与唯一判定）；
--     - 本表：结果账本，一次工具执行一行，【只 INSERT，不提供任何 UPDATE/DELETE 路径】
--       （retention 清理除外），重复投递靠唯一键 + INSERT IGNORE 吸收。
--
--   唯一键为什么是 (task_id, run_id, step_order, tool_call_id)：
--     - step_order 由 _call_llm_for_reply 内的局部计数产生（orchestrator.py:2443
--       `step_order = 0`），续跑/重试同一 run_id 时会从 1 重新计数；
--     - 同一轮 LLM 还可并行发出多个 tool_calls（step_order 逐个递增，但重放时序号会错开），
--       仅靠 (task_id, run_id, step_order) 无法稳定唯一，续跑后的正文会被当成重复而静默丢行——
--       账本最不能接受的就是静默丢。
--     四个维度合起来才是「一次工具执行」的真身份：LLM 给的 tool_call_id 在跨轮、跨续跑间不复用。
--   所以 run_id / tool_call_id 都取 NOT NULL：run_id 缺省时用空串而不是 NULL，
--   因为 MySQL 唯一索引对 NULL 不判重，留 NULL 会让结构性判重整条失效（那时只剩
--   callback_dedup(op='tool_result', request_id) 一道防线，语义上不可控）。
--
--   content 用 MEDIUMTEXT 而非项目其它列的 TEXT(64KB)：入账上限按字符计
--   （Java 侧再校验一次，默认 200000 字符），utf8mb4 最坏 4 字节/字符会越过 64KB。
--   不建物理外键（与 P5 各表一致，一致性由 Java 事务保证）；不建 updated_at
--   （append-only 表带 updated_at 会误导出「可改」语义）。
DROP TABLE IF EXISTS tool_result_events;
CREATE TABLE tool_result_events (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id           BIGINT UNSIGNED NOT NULL COMMENT '所属任务',
  run_id            CHAR(36)        NOT NULL DEFAULT '' COMMENT '运行ID（task_runs.run_id）；无 run/超长时为空串，不用 NULL（唯一键需全非空）',
  step_order        INT             NOT NULL COMMENT '步骤序号（与 task_steps 同口径，每次 run 从 1 起）',
  tool              VARCHAR(64)     NOT NULL COMMENT '工具编码（file_read/web_scrape/shell_exec...）',
  tool_call_id      VARCHAR(64)     NOT NULL COMMENT 'LLM tool_calls 调用ID：与 step_order 共同定位一次工具执行',
  status            VARCHAR(16)     NOT NULL COMMENT 'done/error（软性失败也入账，正文即失败说明）',
  message           VARCHAR(512)    DEFAULT NULL COMMENT '结果摘要（ToolResult.message 原文，与正文分列不混用）',
  content           MEDIUMTEXT      DEFAULT NULL COMMENT '折叠前的完整工具结果文本；超入账上限时存前 N 字符并置 ledger_truncated=1',
  char_count        INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '原文总字符数（截断前，模型侧看到的折叠长度不在本表）',
  ledger_truncated  TINYINT(1)      NOT NULL DEFAULT 0 COMMENT '1=本行 content 被入账上限截断过（原文比 content 更长）',
  source_truncated  TINYINT(1)      NOT NULL DEFAULT 0 COMMENT '1=工具侧先行截断（ToolResult.truncated，如 file_read_max_chars）',
  sha256            CHAR(64)        DEFAULT NULL COMMENT '本行 content 的 sha256（服务端计算，不采信客户端值）；截断行即为原文前缀的摘要',
  duration_ms       INT             DEFAULT NULL COMMENT '工具执行耗时（毫秒）',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_tool_result_events_call (task_id, run_id, step_order, tool_call_id),
  KEY idx_tool_result_events_created (created_at),
  KEY idx_tool_result_events_run (run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工具结果账本（只追加，不修改；P6/A1）';

-- P6 增量合计：新增 1 张表（tool_result_events）；新增后 schema.sql 共 32 张表。
--   写权归属：Java（经 POST /api/v1/callback/tasks/{task_id}/tool-results 回调落库），
--   符合边界铁律 1「业务表只有 Java 能写」；Python 不直连本表。

-- WB-3 增量合计：新增 1 张表（task_event_streams）、task_events +9 列 +2 个唯一键；
--   新增后 schema.sql 共 33 张表。迁移脚本见
--   database/migrations/2026-11-22_agent_event_log.sql（回滚脚本同目录 *_rollback.sql）。
--   写权归属：Java（event 包 EventStore/EventIngestService）；不做历史回填、不分区。

-- ============================================================================
-- WB-19 增量（C3 可选，additive）：team_templates — 团队模板表
-- ============================================================================
--   为什么需要：C1/C2 的 team_plan_v1 只随父任务 work_reports 留痕，无法跨任务复用。
--   WB-19 仅在用户明确「保存为模板」时从已确认快照复制一份到个人模板表；使用时前端把
--   plan 填入既有预览，仍走 POST /tasks/{task_id}/team-plan/confirm 做归属/预算/权限校验。
--   边界：owner-only（无市场/分享/跨租户）；软删除；不建物理外键；不新增 WS/事件/状态；
--   不自动执行；不修改任何既有表。
--   写权归属：Java（team 包 TeamTemplateService）；Python 不直连本表。
DROP TABLE IF EXISTS team_templates;
CREATE TABLE team_templates (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '模板ID，主键',
  user_id        BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID（owner-only；无物理外键）',
  name           VARCHAR(100)    NOT NULL COMMENT '模板名称（1~100 字）',
  description    VARCHAR(500)    DEFAULT NULL COMMENT '模板描述（可选，≤500 字）',
  brief          TEXT            DEFAULT NULL COMMENT '团队 brief（取自 team_plan_v1.brief；仅展示/预填）',
  plan_json      JSON            NOT NULL COMMENT 'team_plan_v1 计划快照（服务端从 work_reports 读取并校验后写入）',
  source_task_id BIGINT UNSIGNED DEFAULT NULL COMMENT '来源父任务ID（tasks.id；无物理外键）',
  use_count      INT             NOT NULL DEFAULT 0 COMMENT '被「从模板加载」次数（POST /{id}/use 原子 +1）',
  last_used_at   DATETIME        DEFAULT NULL COMMENT '最近一次使用时间；NULL=从未使用',
  is_deleted     TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0=正常 1=已删除（不做物理删除）',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_team_templates_user (user_id, is_deleted, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='团队模板表（WB-19；owner-only 个人模板）';

-- WB-19 增量合计：新增 1 张表（team_templates）；新增后 schema.sql 共 34 张表。
--   迁移脚本见 database/migrations/2026-11-24_team_templates.sql
--   （回滚脚本同目录 2026-11-24_team_templates_rollback.sql）。

-- ============================================================================
-- V2-A1 增量（Phase A，additive）：tool_permission_requests — 审批请求状态表
-- ============================================================================
--   为什么需要：审批此前只有 Python 进程内 Future + WS 事件，前端全局单例：
--     并发请求互相覆盖、转发失败即丢、刷新/重连无法补拉、批准与参数/策略无绑定。
--   本表持久化「请求 + 决定」，按 (approval_task_id, request_id) 幂等；owner-only
--   pending 查询供前端任务加载/重连后补拉；Python 回执时复核 tool/args_hash/
--   policy_version/run_id，任一不符即拒绝执行（不静默降级）。
--   边界：只增不改；不建物理外键；不改审批三档语义（allow_once/allow_task/deny，
--   超时=拒绝）；不做 run 自动 resume；Python 不直连本表。
--   写权归属：Java（task 包 ToolPermissionService / ToolPermissionRepository）。
--   迁移脚本见 database/migrations/2026-11-26_tool_permission_requests.sql
--   （回滚脚本同目录 2026-11-26_tool_permission_requests_rollback.sql）。
--   R-03P 增量（additive）：新增 reason_code（拒绝/结束原因码，旧行 NULL），
--   迁移脚本见 database/migrations/2026-11-27_tool_permission_reason.sql
--   （回滚脚本同目录 2026-11-27_tool_permission_reason_rollback.sql）。
DROP TABLE IF EXISTS tool_permission_requests;
CREATE TABLE tool_permission_requests (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键',
  request_id       VARCHAR(64)     NOT NULL COMMENT '许可请求ID（Python 生成，WS 事件同源）',
  task_id          BIGINT UNSIGNED NOT NULL COMMENT '实际执行任务ID（团队/委派时为子任务）',
  approval_task_id BIGINT UNSIGNED NOT NULL COMMENT '审批面板/回执归属任务ID（通常为父任务或本任务）',
  user_id          BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID',
  agent_id         BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID',
  run_id           VARCHAR(36)     NOT NULL DEFAULT '' COMMENT '运行ID（task_runs.run_id）；空串仅为兼容占位，新注册必须非空',
  tool             VARCHAR(64)     NOT NULL COMMENT '工具编码（shell_exec/code_exec/mcp__*/kwey_write...）',
  risk             VARCHAR(16)     NOT NULL DEFAULT 'exec' COMMENT '风险级别：exec/write/external',
  args_json        TEXT            DEFAULT NULL COMMENT '工具入参快照（JSON 文本；断线补拉时展示命令原文）',
  args_hash        CHAR(64)        NOT NULL COMMENT '规范化参数 SHA-256（64 位小写十六进制）',
  policy_version   VARCHAR(64)     NOT NULL COMMENT '发起审批时的 Mandate 策略版本',
  status           VARCHAR(16)     NOT NULL DEFAULT 'requested' COMMENT 'requested/submitting/approved/denied/failed/expired',
  decision         VARCHAR(16)     DEFAULT NULL COMMENT '用户决定：allow_once/allow_task/deny',
  reason           VARCHAR(512)    DEFAULT NULL COMMENT '请求说明（给用户看的原因）',
  reason_code      VARCHAR(32)     DEFAULT NULL COMMENT '拒绝/结束原因码（R-03P）：user/timeout/no_approver/unavailable/policy/no_context；NULL=历史行或批准',
  last_error       VARCHAR(256)    DEFAULT NULL COMMENT '最近一次转发失败原因（可重试；不改变决策语义）',
  workspace_path   VARCHAR(1024)   DEFAULT NULL COMMENT '当前工作区路径',
  step_order       INT             DEFAULT NULL COMMENT '对应任务步骤序号（可空）',
  tool_call_id     VARCHAR(64)     DEFAULT NULL COMMENT 'LLM tool_call_id（可空；仅用于前端工具卡映射）',
  expires_at       DATETIME        NOT NULL COMMENT '过期时间；pending 查询按此判断（过期视为 expired）',
  decided_by       BIGINT UNSIGNED DEFAULT NULL COMMENT '决定用户ID',
  decided_at       DATETIME        DEFAULT NULL COMMENT '决定时间',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_tool_permission_requests (approval_task_id, request_id),
  KEY idx_tool_permission_requests_pending (approval_task_id, status, expires_at),
  KEY idx_tool_permission_requests_task (task_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='高风险工具审批请求状态表（V2-A1；owner-only 持久化 + 幂等 + 参数绑定）';

-- V2-A1 增量合计：新增 1 张表（tool_permission_requests）；新增后 schema.sql 共 35 张表。

-- ============================================================================
-- H3A-J 增量（Batch3A，additive）：harness_jobs — Harness 后台 Job 控制面
-- ============================================================================
--   为什么需要：后台命令（shell_exec/code_exec background=true）需要持久化的 Job 真源，
--     Java 负责 claim/fencing/租约/配额/取消状态机/输出游标/事件投影，Python 执行并心跳上报。
--   状态：queued/running/cancel_requested/succeeded/failed/timed_out/cancelled/
--     cancel_failed/unknown；终态 = succeeded/failed/timed_out/cancelled/cancel_failed；
--     unknown 非终态但禁止自动重跑（租约清扫产物，交人工/3B 对账）。
--   边界：不建物理外键；后台参数不落 Java（只存 args_hash/args_preview）；
--     人工 retry 仅复制元数据，Python claim 后从原 Job request.json 重放并校验参数；
--     spool 正文留在 .run/harness-spool，公共输出 API 按 user_id/task_id/job_id/stream 构造路径；
--     终态写 output_retention_until，由清理器按保留期处理。
--   写权归属：Java（harness 包 HarnessJobService）；Python 只经内部 API 读写。
--   迁移脚本见 database/migrations/2026-11-28_harness_jobs.sql
--   （回滚脚本同目录 2026-11-28_harness_jobs_rollback.sql）。
DROP TABLE IF EXISTS harness_jobs;
CREATE TABLE harness_jobs (
  job_id                 VARCHAR(36)  NOT NULL COMMENT 'Job ID（Java 生成 UUID，跨进程唯一）',
  idempotency_key        CHAR(64)     NOT NULL COMMENT '幂等键：sha256(user_id|task_id|run_id|tool_call_id|tool|args_hash)',
  task_id                BIGINT       NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  run_id                 VARCHAR(64)  DEFAULT NULL COMMENT '来源运行ID（task_runs.run_id；可空）',
  retry_of_job_id        VARCHAR(36)  DEFAULT NULL COMMENT '人工重试来源 Job ID（NULL=原始 Job）',
  retry_depth            INT          NOT NULL DEFAULT 0 COMMENT '人工重试层数（0..3）',
  agent_id               BIGINT       DEFAULT NULL COMMENT '执行 Agent ID（从 tasks 行解析，不信任调用方）',
  user_id                BIGINT       NOT NULL COMMENT '归属用户ID（从 tasks 行解析，公共 API 据此隔离）',
  tool                   VARCHAR(64)  NOT NULL COMMENT '工具编码（shell_exec/code_exec）',
  args_hash              CHAR(64)     NOT NULL COMMENT '规范化参数 SHA-256（命令原文不落 Java）',
  args_preview           VARCHAR(512) NOT NULL DEFAULT '' COMMENT '参数短预览（≤512 字符；不含密钥/正文）',
  state                  VARCHAR(24)  NOT NULL COMMENT 'queued/running/cancel_requested/succeeded/failed/timed_out/cancelled/cancel_failed/unknown',
  attempt_no             INT          NOT NULL DEFAULT 0 COMMENT 'claim 次数（0=未被执行者领取）',
  timeout_seconds        INT          NOT NULL DEFAULT 900 COMMENT '后台超时秒数（创建时钳制 [1, max-timeout]）',
  container_name         VARCHAR(128) DEFAULT NULL COMMENT '执行容器名（心跳上报；3B 孤儿对账用）',
  worker_id              VARCHAR(64)  DEFAULT NULL COMMENT '最近 claim 的执行者ID；租约清扫置 NULL',
  fencing_token          CHAR(64)     DEFAULT NULL COMMENT 'fencing 令牌（claim 生成；旧令牌写入 409）；租约清扫置 NULL',
  lease_expires_at       DATETIME(3)  DEFAULT NULL COMMENT '租约到期时间（心跳续约；过期由 Java 清扫器置 unknown）',
  exit_code              INT          DEFAULT NULL COMMENT '进程退出码（结果上报；NULL=未结束/未知）',
  timed_out              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否超时被 kill（1=是）',
  cancelled              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否被取消（1=是）',
  truncated              TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '输出是否因配额被截断（1=是）',
  stdout_bytes           BIGINT       NOT NULL DEFAULT 0 COMMENT 'stdout 累计字节数（Python 上报）',
  stderr_bytes           BIGINT       NOT NULL DEFAULT 0 COMMENT 'stderr 累计字节数（Python 上报）',
  spool_ref              VARCHAR(255) NOT NULL DEFAULT '' COMMENT 'spool 相对引用（{user_id}/{task_id}/{job_id}）；空=无输出',
  error_code             VARCHAR(64)  DEFAULT NULL COMMENT '错误码（如 exec_failed/timeout/kill_failed；短枚举）',
  error_message          VARCHAR(512) DEFAULT NULL COMMENT '错误摘要（≤512 字符；禁止正文/宿主路径）',
  cancel_requested_at    DATETIME(3)  DEFAULT NULL COMMENT '用户/任务 stop 发起取消的时间（confirmed 之前）',
  created_at             DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  started_at             DATETIME(3)  DEFAULT NULL COMMENT '首次 claim 开始时间',
  finished_at            DATETIME(3)  DEFAULT NULL COMMENT '进入终态的时间（unknown 不写）',
  output_retention_until DATETIME(3)  DEFAULT NULL COMMENT '输出保留截止（结果落库时写；3B 清理依据）',
  PRIMARY KEY (job_id),
  UNIQUE KEY uk_harness_jobs_idempotency_key (idempotency_key),
  -- M4：retry_of_job_id 唯一化「同一原 Job 的直接 retry 来源」。MySQL 唯一索引允许多个 NULL，
  --   故原始 Job（retry_of_job_id IS NULL）互不影响，只有非 NULL 的直接 retry 来源被唯一化。
  UNIQUE KEY uk_harness_jobs_retry_of (retry_of_job_id),
  KEY idx_harness_jobs_task_created (task_id, created_at),
  KEY idx_harness_jobs_state_lease (state, lease_expires_at),
  KEY idx_harness_jobs_user_state (user_id, state),
  CONSTRAINT chk_harness_jobs_retry_depth CHECK (retry_depth BETWEEN 0 AND 3)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Harness 后台 Job 控制面（H3A-J；claim/fencing/租约/配额/输出游标）';

-- H3A-J 增量合计：新增 1 张表（harness_jobs）；新增后 schema.sql 共 36 张表。

-- ============================================================================
-- C3-C 增量（Batch3C，additive）：tool_executions / tool_execution_attempts — 工具执行账本
-- ============================================================================
--   为什么需要：工具执行需要可追溯真源（一次逻辑调用 + 每次实际尝试），支撑重试/unknown
--     人工确认/审计；Java 提供内部 API 创建（幂等键）/attempt 开始与结束/finish/查询。
--   状态机（设计 §7.2）：pending → running → succeeded/failed/unknown；
--     failed → retry_wait → running；succeeded/unknown 不可逆，unknown 禁止自动重跑（C6）。
--   边界：不建物理外键；完整参数不落 Java（只存 args_hash/args_preview）；正文留在
--     LangGraph checkpoint / tool_result_events；不建第二套 Job/队列。
--   写权归属：Java（tool/ledger 包）；Python 只经 /api/v1/internal/tool-executions 读写。
--   迁移脚本见 database/migrations/2026-11-28_tool_ledger.sql
--   （回滚脚本同目录 2026-11-28_tool_ledger_rollback.sql）。
DROP TABLE IF EXISTS tool_execution_attempts;
DROP TABLE IF EXISTS tool_executions;
CREATE TABLE tool_executions (
  execution_id  VARCHAR(36)  NOT NULL COMMENT '逻辑执行ID（Java 生成 UUID，跨进程唯一）',
  idempotency_key CHAR(64)   NOT NULL COMMENT '幂等键：sha256(task_id|run_id|step_order|tool_call_id|tool|args_hash)',
  task_id       BIGINT       NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  run_id        VARCHAR(64)  DEFAULT NULL COMMENT '来源运行ID（task_runs.run_id；可空）',
  step_order    INT          NOT NULL COMMENT 'ReAct 步骤序号（与 task_steps.step_order 同口径）',
  tool_call_id  VARCHAR(64)  NOT NULL COMMENT 'LLM tool_calls 调用ID（与 step_order 共同定位一次调用）',
  tool          VARCHAR(64)  NOT NULL COMMENT '工具编码（file_read/shell_exec/...）',
  args_hash     CHAR(64)     NOT NULL COMMENT '规范化参数 SHA-256（参数原文不落 Java）',
  args_preview  VARCHAR(512) NOT NULL DEFAULT '' COMMENT '参数短预览（≤512 字符；不含密钥/正文）',
  retry_mode    VARCHAR(16)  NOT NULL DEFAULT 'never' COMMENT '重试策略快照：never/transient/idempotent',
  max_attempts  INT          NOT NULL DEFAULT 1 COMMENT '最大 attempt 数（策略快照；设计 §7.5 上限 3）',
  state         VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/running/succeeded/failed/unknown/retry_wait',
  attempt_count INT          NOT NULL DEFAULT 0 COMMENT '已创建 attempt 数（以 attempts 唯一键为准）',
  result_ref    VARCHAR(255) DEFAULT NULL COMMENT '结果引用（Job ID 或 tool_result_event 引用；不存正文）',
  error_class   VARCHAR(32)  DEFAULT NULL COMMENT 'RetryableTransient/NonRetryable/OutcomeUnknown/SideEffectCommitted',
  error_code    VARCHAR(64)  DEFAULT NULL COMMENT '错误码（短枚举；便于检索）',
  error_message VARCHAR(512) DEFAULT NULL COMMENT '错误摘要（≤512 字符；禁止正文/宿主路径）',
  created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近状态变更时间',
  finished_at   DATETIME(3)  DEFAULT NULL COMMENT '进入终态的时间（unknown 也写；retry_wait 不写）',
  PRIMARY KEY (execution_id),
  UNIQUE KEY uk_tool_executions_idempotency_key (idempotency_key),
  KEY idx_tool_executions_task_created (task_id, created_at),
  KEY idx_tool_executions_run_step (run_id, step_order),
  KEY idx_tool_executions_state_updated (state, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='工具执行账本：一次逻辑工具调用（C3-C；Java 单写，参数只存 hash/preview）';
CREATE TABLE tool_execution_attempts (
  attempt_id    VARCHAR(36)  NOT NULL COMMENT '尝试ID（Java 生成 UUID）',
  execution_id  VARCHAR(36)  NOT NULL COMMENT '所属逻辑执行ID（tool_executions.execution_id；逻辑关联，无物理外键）',
  attempt_no    INT          NOT NULL COMMENT '第几次尝试（从 1 起，(execution_id, attempt_no) 唯一）',
  state         VARCHAR(16)  NOT NULL DEFAULT 'running' COMMENT 'running/succeeded/failed/unknown（attempt 不承载 retry_wait）',
  worker_id     VARCHAR(64)  DEFAULT NULL COMMENT '执行者ID（进程内唯一）',
  fencing_token CHAR(64)     DEFAULT NULL COMMENT 'fencing 令牌快照（旧 attempt 迟到写入由 Java 拒绝）',
  started_at    DATETIME(3)  DEFAULT NULL COMMENT '本次尝试开始时间',
  finished_at   DATETIME(3)  DEFAULT NULL COMMENT '本次尝试结束时间',
  duration_ms   INT          DEFAULT NULL COMMENT '耗时毫秒（Java 依据时间列计算，不采信客户端）',
  error_class   VARCHAR(32)  DEFAULT NULL COMMENT '错误分类（与 tool_executions.error_class 同口径）',
  result_ref    VARCHAR(255) DEFAULT NULL COMMENT '结果引用（Job ID 或 tool_result_event 引用；不存正文）',
  PRIMARY KEY (attempt_id),
  UNIQUE KEY uk_tool_execution_attempts_no (execution_id, attempt_no),
  -- H2-01：attempt TTL 清理谓词索引（state 等值前缀 + finished_at 范围），
  --   迁移见 database/migrations/2026-11-29_attempt_ttl.sql。
  KEY idx_tool_execution_attempts_state_finished (state, finished_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='工具执行账本：每次实际尝试（C3-C；旧 attempt 不得覆盖新 attempt）';

-- C3-C 增量合计：新增 2 张表（tool_executions/tool_execution_attempts）；新增后 schema.sql 共 39 张表。

-- ============================================================================
-- K-C 增量（Batch4，additive）：Autonomy Kernel 契约表
--   agent_goals / agent_inbox / agent_policies / agent_outbox
-- ============================================================================
--   为什么需要：Autonomy Kernel 需要持久目标（跨 run）、事件收件箱（去重/租约/背压）、
--     用户/目标策略（等级/预算/DND）与可靠投递 Outbox（去重/重试/死信）。
--   边界：不建物理外键（归属只做逻辑校验）；不建 agent_proposals（提案走
--     agent_inbox.event_type='proposal'，同 goal pending 提案最多 1 条由服务层保证）；
--     正文只留 agent_outbox.body，不入事件/日志；不改既有表与事件语义。
--   写权归属：Java（autonomy 包）；Python 只经 /api/v1/internal/inbox|outbox 读写。
--   迁移脚本见 database/migrations/2026-11-28_autonomy_kernel.sql
--   （回滚脚本同目录 2026-11-28_autonomy_kernel_rollback.sql）。
DROP TABLE IF EXISTS agent_outbox;
DROP TABLE IF EXISTS agent_inbox;
DROP TABLE IF EXISTS agent_policies;
DROP TABLE IF EXISTS agent_goals;
CREATE TABLE agent_goals (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '目标ID，主键',
  user_id           BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（JWT 解析；逻辑关联 users.id）',
  agent_id          BIGINT UNSIGNED DEFAULT NULL COMMENT '执行 Agent ID（可空；逻辑关联 agent_configs.id）',
  title             VARCHAR(255)    NOT NULL COMMENT '目标标题',
  objective         TEXT            DEFAULT NULL COMMENT '目标描述（给模型/用户看的意图）',
  success_criteria  TEXT            DEFAULT NULL COMMENT '成功标准（可验证；K-G 验证依据）',
  status            VARCHAR(16)     NOT NULL DEFAULT 'active' COMMENT 'active/paused/achieved/abandoned',
  paused_by         VARCHAR(16)     DEFAULT NULL COMMENT '暂停来源：user/pause_all（K-02；NULL=非暂停态或历史数据未标注）',
  priority          INT             NOT NULL DEFAULT 50 COMMENT '优先级（数值越大越优先；默认 50）',
  autonomy_level    VARCHAR(16)     NOT NULL DEFAULT 'L2' COMMENT '自主等级（L1/L2/L3；默认 L2）',
  budget_json       JSON            DEFAULT NULL COMMENT '目标预算快照（token/费用/时长/工具次数/并发）',
  next_action_at    DATETIME(3)     DEFAULT NULL COMMENT '下一次可自主推进时间（调度器扫描依据）',
  expires_at        DATETIME(3)     DEFAULT NULL COMMENT '目标过期时间（到期不再自主执行）',
  current_task_id   BIGINT UNSIGNED DEFAULT NULL COMMENT '当前关联任务ID（逻辑关联 tasks.id；可空）',
  loop_state_json   JSON            DEFAULT NULL COMMENT 'K2-LOOP 状态：最近处理 run/自动续跑次数/无进展计数/证据哈希/判定',
  version           INT             NOT NULL DEFAULT 1 COMMENT '版本号（Java 乐观锁；每次更新 +1）',
  created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_agent_goals_user_status (user_id, status),
  KEY idx_agent_goals_status_next (status, next_action_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：持久目标（K-C；Java 单写，跨 task_run 存活）';
CREATE TABLE agent_inbox (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '收件箱行ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（去重键输入；逻辑关联 users.id）',
  goal_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联目标ID（逻辑关联 agent_goals.id；可空）',
  event_type    VARCHAR(64)     NOT NULL COMMENT '事件类型（含 proposal；canonical 事件名同口径）',
  source        VARCHAR(64)     NOT NULL COMMENT '来源（scheduler/task/daymind/memory/user/system 等）',
  source_id     VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '来源内唯一ID（参与 dedupe；空串而非 NULL）',
  payload_json  JSON            DEFAULT NULL COMMENT '事件载荷（提案含 goal_id/task_id/plan_hash/risk/summary）',
  dedupe_key    CHAR(64)        NOT NULL COMMENT '去重键：sha256(event_type|source|source_id|user_id)',
  status        VARCHAR(16)     NOT NULL DEFAULT 'pending' COMMENT 'pending/processing/done/dropped/failed',
  available_at  DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '可被调度/领取的时间',
  claimed_by    VARCHAR(64)     DEFAULT NULL COMMENT '当前租约持有者（内部字段；公共 DTO 不暴露）',
  lease_until   DATETIME(3)     DEFAULT NULL COMMENT '租约到期时间（内部字段；过期可被重新领取）',
  attempts      INT             NOT NULL DEFAULT 0 COMMENT '领取/处理尝试次数',
  last_error    VARCHAR(512)    DEFAULT NULL COMMENT '最近一次失败摘要（≤512 字符；禁止正文）',
  created_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  processed_at  DATETIME(3)     DEFAULT NULL COMMENT '进入终态（done/dropped/failed）的时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_inbox_dedupe_key (dedupe_key),
  KEY idx_agent_inbox_status_available (status, available_at),
  KEY idx_agent_inbox_user_event_type (user_id, event_type),
  KEY idx_agent_inbox_goal (goal_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：待评估事件/提案（K-C；dedupe_key 唯一，提案走 event_type=proposal）';
CREATE TABLE agent_policies (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '策略ID，主键',
  user_id            BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  scope_type         VARCHAR(16)     NOT NULL COMMENT '作用域：user/goal/agent',
  scope_id           BIGINT UNSIGNED DEFAULT NULL COMMENT '作用域ID（user 作用域为 NULL；goal/agent 为目标/Agent ID）',
  autonomy_level     VARCHAR(16)     NOT NULL DEFAULT 'L2' COMMENT '自主等级（L1/L2/L3；默认 L2）',
  allowed_tools_json JSON            DEFAULT NULL COMMENT '允许工具范围（JSON；NULL=按默认策略）',
  budget_json        JSON            DEFAULT NULL COMMENT '预算策略（JSON；token/费用/时长/工具次数/并发）',
  dnd_json           JSON            DEFAULT NULL COMMENT '免打扰策略（JSON；默认 22:00–08:00）',
  enabled            TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '自主能力开关：1=启用 0=暂停（不停止用户任务）',
  version            INT             NOT NULL DEFAULT 1 COMMENT '版本号（Java 乐观锁；每次更新 +1）',
  created_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_policies_scope (user_id, scope_type, scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：自主策略（K-C；user/goal/agent 作用域，DND/预算/工具白名单）';
CREATE TABLE agent_outbox (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '投递消息ID，主键',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  channel         VARCHAR(16)     NOT NULL COMMENT '渠道：daymind/ws/tauri/inbox',
  priority        VARCHAR(8)      NOT NULL DEFAULT 'normal' COMMENT '优先级：high/normal/low',
  title           VARCHAR(255)    NOT NULL COMMENT '消息标题',
  body            TEXT            DEFAULT NULL COMMENT '消息正文（只留本表；不入事件/日志）',
  dedupe_key      CHAR(64)        NOT NULL COMMENT '去重/合并键（生产者定义；CHAR(64) 十六进制）',
  status          VARCHAR(12)     NOT NULL DEFAULT 'pending' COMMENT 'pending/sent/failed/dead',
  next_attempt_at DATETIME(3)     DEFAULT NULL COMMENT '下一次投递尝试时间（投递器扫描依据）',
  expires_at      DATETIME(3)     DEFAULT NULL COMMENT '过期时间（过期不再投递）',
  related_task_id BIGINT UNSIGNED DEFAULT NULL COMMENT '关联任务ID（逻辑关联 tasks.id；可空）',
  attempts        INT             NOT NULL DEFAULT 0 COMMENT '投递尝试次数（超过上限置 dead）',
  last_error      VARCHAR(512)    DEFAULT NULL COMMENT '最近一次投递失败摘要（≤512 字符）',
  sent_at         DATETIME(3)     DEFAULT NULL COMMENT '发送成功时间（status=sent 时写）',
  created_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_outbox_dedupe_key (dedupe_key),
  KEY idx_agent_outbox_status_next (status, next_attempt_at),
  KEY idx_agent_outbox_user_created (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy Kernel：可靠投递/主动消息 Outbox（K-C；去重/重试/死信，正文只留本表）';

-- K-C 增量合计：新增 4 张表（agent_goals/agent_inbox/agent_policies/agent_outbox）；
-- 新增后 schema.sql 共 43 张表（39 + 4；不建 agent_proposals）。

-- ============================================================================
-- K-EVENT 增量（Batch4，additive）：Autonomy 审计事件独立表
--   agent_events
-- ============================================================================
--   为什么需要：K-J1/J2 把 goal_*/inbox_*/outbox_* 事件写入 task_events 的哨兵
--     task_id=0，所有用户共享 stream 0，缺用户隔离与任务归属（K-G 阻塞项）。
--   边界：按 user_id 隔离；event_type 必须已在 EventRegistry 登记；payload 只允许
--     id/枚举/版本/计数/短码（正文留在 agent_inbox.payload_json / agent_outbox.body）；
--     不建物理外键；不改 task_events/task_event_streams 与既有事件语义；
--     不迁移历史 task_id=0 行（K-J1/J2 未提交）。
--   写权归属：Java（autonomy 包 AgentEventStore，同业务事务、fail-closed）。
--   迁移脚本见 database/migrations/2026-11-29_agent_events.sql
--   （回滚脚本同目录 2026-11-29_agent_events_rollback.sql）。
DROP TABLE IF EXISTS agent_events;
CREATE TABLE agent_events (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '审计事件ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（隔离维度；逻辑关联 users.id）',
  event_type    VARCHAR(32)     NOT NULL COMMENT 'canonical 事件名（必须已登记 EventRegistry）',
  goal_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联目标ID（逻辑关联 agent_goals.id；可空）',
  inbox_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '关联收件箱行ID（逻辑关联 agent_inbox.id；可空）',
  outbox_id     BIGINT UNSIGNED DEFAULT NULL COMMENT '关联投递行ID（逻辑关联 agent_outbox.id；可空）',
  payload_json  JSON            DEFAULT NULL COMMENT '短载荷（只含 id/枚举/版本/计数/短码；禁止正文）',
  semantic_key  VARCHAR(191)    DEFAULT NULL COMMENT '稳定语义键（同用户同 event_type+semantic_key 重复投递吸收）',
  created_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '事件发生时间（服务端时钟）',
  PRIMARY KEY (id),
  KEY idx_agent_events_user_created (user_id, created_at),
  KEY idx_agent_events_type_created (event_type, created_at),
  KEY idx_agent_events_goal (goal_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy 审计事件（K-EVENT；按 user_id 隔离，不再写 task_events.task_id=0）';

-- K-EVENT 增量合计：新增 1 张表（agent_events）；
-- 新增后 schema.sql 共 44 张表（43 + 1）。

-- ============================================================================
-- H3-01 增量（Wave C，additive）：task_run_recoveries — 任务运行恢复记录与状态机
-- ============================================================================
--   为什么需要：安全恢复必须先有可审计的「恢复尝试」真源（来源 run/目标 run/原因/状态/
--     幂等键/租约），否则无法证明「同一次故障只恢复一次、终态不回退、旧 worker 不抢占」。
--   状态机：pending → claimed → dispatching → running → succeeded；
--     旁路 pending/claimed/dispatching/running → failed | cancelled；
--     终态 = succeeded/failed/cancelled，终态不可回退。
--   唯一性：recovery_id 唯一；dedup_key = sha256(task_id|source_run_id|reason) 唯一（不含
--     target_run_id，重复提交命中既有行）；(source_run_id, target_run_id) 唯一（同一对 run
--     最多一条恢复记录，审计口径）。
--   边界：不建物理外键；不做恢复执行/不创建 task_runs/不写 canonical event（H3-02 起）；
--     不改 EventRegistry/contracts/orchestrator；过期租约清扫留给后续卡。
--   写权归属：Java（harness/recovery 包 TaskRunRecoveryService）。
--   迁移脚本见 database/migrations/2026-12-01_task_run_recoveries.sql
--   （回滚脚本同目录 2026-12-01_task_run_recoveries_rollback.sql）。
DROP TABLE IF EXISTS task_run_recoveries;
CREATE TABLE task_run_recoveries (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '自增主键',
  recovery_id   VARCHAR(36)  NOT NULL COMMENT '恢复记录ID（Java 生成 UUID，跨进程唯一）',
  task_id       BIGINT UNSIGNED NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（tasks.user_id 快照；查询隔离维度）',
  source_run_id VARCHAR(36)  NOT NULL COMMENT '被恢复的源运行ID（task_runs.run_id；UUID）',
  target_run_id VARCHAR(36)  NOT NULL COMMENT '恢复目标运行ID（task_runs.run_id；UUID，不得等于 source）',
  reason        VARCHAR(64)  NOT NULL COMMENT '恢复原因（waiting_input/clean_boundary/...；短枚举，小写归一）',
  policy        VARCHAR(32)  NOT NULL DEFAULT 'waiting_input_rehang' COMMENT '恢复策略（H3-02 白名单：仅 waiting_input_rehang）',
  status        VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/claimed/dispatching/running/succeeded/failed/cancelled',
  dedup_key     CHAR(64)     NOT NULL COMMENT '幂等键：sha256(task_id|source_run_id|reason)；不含 target_run_id',
  claimed_by    VARCHAR(64)  DEFAULT NULL COMMENT '当前恢复执行者ID（claim 写入；非 owner 不得迁移）',
  lease_until   DATETIME(3)  DEFAULT NULL COMMENT '租约到期（claim/非终态迁移续租；过期后迁移失败）',
  attempts      INT          NOT NULL DEFAULT 0 COMMENT '成功 claim 次数（每次 claim +1）',
  last_error    VARCHAR(512) DEFAULT NULL COMMENT '最近错误摘要（≤512 字符；禁止正文/密钥/宿主路径）',
  created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近状态变更时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_run_recoveries_recovery_id (recovery_id),
  UNIQUE KEY uk_task_run_recoveries_dedup_key (dedup_key),
  -- 同一「源 run → 目标 run」最多一条恢复记录（审计口径）。
  UNIQUE KEY uk_task_run_recoveries_source_target (source_run_id, target_run_id),
  KEY idx_task_run_recoveries_target (target_run_id),
  KEY idx_task_run_recoveries_policy_source (policy, source_run_id),
  KEY idx_task_run_recoveries_task_created (task_id, created_at),
  KEY idx_task_run_recoveries_status_lease (status, lease_until),
  KEY idx_task_run_recoveries_user_created (user_id, created_at),
  CONSTRAINT chk_task_run_recoveries_status
    CHECK (status IN ('pending','claimed','dispatching','running','succeeded','failed','cancelled')),
  CONSTRAINT chk_task_run_recoveries_distinct_runs
    CHECK (source_run_id <> target_run_id),
  CONSTRAINT chk_task_run_recoveries_attempts CHECK (attempts >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='任务运行恢复记录（H3-01；dedupe + 单赢家 claim + owner/租约守卫的状态机）';

-- H3-01 增量合计：新增 1 张表（task_run_recoveries）；
-- 新增后 schema.sql 共 45 张表（44 + 1）。

-- ============================================================================
-- 右侧栏增强增量（2026-12-10，additive）：deployed_sites / integration_dispatches
-- ============================================================================
--   为什么需要：右侧栏新增「部署站点」与「Kwey/DayMind 派发」能力，需要可追溯真源。
--   边界：deployed_sites 不复制文件，只登记 token → 工作区路径的只读映射；
--     integration_dispatches 只存派发摘要与外部引用，不存正文/密钥；均不建物理外键。
--   迁移脚本见 database/migrations/2026-12-10_sidebar_sites_dispatch.sql
--   （回滚脚本同目录 2026-12-10_sidebar_sites_dispatch_rollback.sql）。
DROP TABLE IF EXISTS deployed_sites;
CREATE TABLE deployed_sites (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '站点ID，主键',
  user_id        BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  task_id        BIGINT UNSIGNED NOT NULL COMMENT '来源任务ID（逻辑关联 tasks.id）',
  name           VARCHAR(100)    NOT NULL COMMENT '站点名称（用户可读）',
  workspace_path VARCHAR(500)    NOT NULL COMMENT '发布时工作区绝对路径快照',
  entry_path     VARCHAR(500)    NOT NULL DEFAULT 'index.html' COMMENT '入口相对路径（默认 index.html）',
  token          CHAR(32)        NOT NULL COMMENT '公开访问 token（32 位小写十六进制）',
  status         VARCHAR(16)     NOT NULL DEFAULT 'active' COMMENT 'active=可访问；paused=暂停',
  is_deleted     TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：1=已删除',
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_deployed_sites_token (token),
  KEY idx_deployed_sites_user_created (user_id, created_at),
  KEY idx_deployed_sites_task (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工作区静态站点发布（只读对外服务，不复制文件）';

DROP TABLE IF EXISTS integration_dispatches;
CREATE TABLE integration_dispatches (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '派发记录ID，主键',
  user_id      BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  task_id      BIGINT UNSIGNED NOT NULL COMMENT '来源任务ID（逻辑关联 tasks.id）',
  target       VARCHAR(16)     NOT NULL COMMENT '目标生态：kwey / daymind',
  title        VARCHAR(200)    NOT NULL COMMENT '派发标题',
  external_ref VARCHAR(255)    DEFAULT NULL COMMENT '外部引用：kwey 笔记路径 / daymind 任务 id 列表（逗号分隔）',
  status       VARCHAR(24)     NOT NULL DEFAULT 'created' COMMENT 'created/pending/completed/failed（轮询更新）',
  detail       TEXT            DEFAULT NULL COMMENT '可读详情（外部返回摘要；不含密钥）',
  is_deleted   TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：1=已删除',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_integration_dispatches_user_created (user_id, created_at),
  KEY idx_integration_dispatches_task (task_id),
  KEY idx_integration_dispatches_target_status (target, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Kwey/DayMind 会话派发记录与状态';

-- 右侧栏增强增量合计：新增 2 张表（deployed_sites / integration_dispatches）。

-- ============================================================================
-- 十四、项目工作区与 MCP 增量（2026-12-11）
--     项目 = 本地文件夹工作区；会话挂在项目下（sessions.project_id）。
--     MCP 服务器全局配置 + Agent 勾选绑定；凭据加密后存 env_encrypted / headers_encrypted。
-- ============================================================================

DROP TABLE IF EXISTS projects;
CREATE TABLE projects (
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

DROP TABLE IF EXISTS mcp_servers;
CREATE TABLE mcp_servers (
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
  is_deleted          TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0-正常 1=已删除',
  deleted_at          DATETIME        DEFAULT NULL COMMENT '软删除时间',
  created_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at          DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_mcp_servers_user (user_id, is_deleted, enabled),
  KEY idx_mcp_servers_preset (preset_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='MCP 服务器配置表';

DROP TABLE IF EXISTS agent_mcp_servers;
CREATE TABLE agent_mcp_servers (
  agent_id   BIGINT UNSIGNED NOT NULL COMMENT 'Agent ID，逻辑关联 agent_configs.id',
  server_id  BIGINT UNSIGNED NOT NULL COMMENT 'MCP 服务器 ID，逻辑关联 mcp_servers.id',
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '绑定时间',
  PRIMARY KEY (agent_id, server_id),
  KEY idx_agent_mcp_servers_server (server_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent 与 MCP 服务器绑定表';

-- 项目与 MCP 增量合计：新增 3 张表（projects / mcp_servers / agent_mcp_servers）。
-- ============================================================================
-- 十五、规格文档增量（2026-12-13，additive）：spec_documents
-- ============================================================================
--   为什么需要：右栏「规格文档」面板要做 Kiro 风格规格（需求 / 设计 / 任务三段），
--     需要按用户持久化正文，而不是每次重建。
--   边界：三段正文均为可空 Markdown（允许空字符串）；只按 user_id 隔离，不建物理外键；
--     列表按 updated_at 倒序，故建 (user_id, updated_at) 联合索引。
--   迁移脚本见 database/migrations/2026-12-13_spec_documents.sql
--   （回滚脚本同目录 2026-12-13_spec_documents_rollback.sql）。
DROP TABLE IF EXISTS spec_documents;
CREATE TABLE spec_documents (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '规格文档ID，主键',
  user_id     BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（逻辑关联 users.id）',
  title       VARCHAR(200)    NOT NULL COMMENT '标题（去空白后 1-200 字符）',
  requirement MEDIUMTEXT      DEFAULT NULL COMMENT '需求段落（Markdown，可空）',
  design      MEDIUMTEXT      DEFAULT NULL COMMENT '设计段落（Markdown，可空）',
  tasks       MEDIUMTEXT      DEFAULT NULL COMMENT '任务段落（Markdown，可空）',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  KEY idx_spec_documents_user (user_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='规格文档表（需求/设计/任务三段）';

-- 规格文档增量合计：新增 1 张表（spec_documents）。

-- CLC-R1 W0-B 增量（additive）：task_handoffs — 任务交接契约（只追加）
-- ============================================================================
--   为什么需要：跨会话恢复只靠 checkpoint 只能接进度，接不上「欠了什么/下一步/
--     哪些结论已被证伪」。task_handoffs 保存有界、可消费、可重放的交接契约。
--   字段与 doc/电子规划/ag/design/CLC-R1-升级修复/03-上下文配方与交接契约.md
--     §4.3 逐项一致；契约接口见 contracts/openapi/java-api.yaml
--     （POST/GET /api/v1/callback/tasks/{task_id}/handoffs[/latest]）。
--   边界：
--     - 只追加：W0-B 不提供 UPDATE/DELETE 契约，审计记录不覆盖；
--     - payload_json ≤16KB，只放引用/摘要/短枚举，不放工具正文、完整对话、
--       token/密钥/Authorization 或原始 trace；写入前由 Java 做敏感信息扫描；
--     - 唯一键 (task_id, run_id, handoff_hash) 保证同 payload 重复提交幂等；
--     - 不建物理外键（与 task_run_recoveries/tool_result_events 同风格，
--       任务/用户归属由 Java 按 tasks.id + tasks.user_id 逻辑校验）。
--   写权归属：Java（callback 包，X-Internal-Key 通道）。
--   迁移脚本见 database/migrations/2026-12-02_task_handoffs.sql
--   （回滚脚本同目录 2026-12-02_task_handoffs_rollback.sql）。
DROP TABLE IF EXISTS task_handoffs;
CREATE TABLE task_handoffs (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id          BIGINT UNSIGNED NOT NULL,
  run_id           CHAR(36) NOT NULL DEFAULT '',
  session_id       VARCHAR(64) NOT NULL DEFAULT '',
  user_id          BIGINT UNSIGNED NOT NULL,
  contract_version INT NOT NULL,
  handoff_hash     CHAR(64) NOT NULL,
  payload_json     JSON NOT NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_handoffs_hash (task_id, run_id, handoff_hash),
  KEY idx_task_handoffs_latest (task_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='任务交接契约（只追加；payload 有界，不放原始 trace）';

-- CLC-R1 W0-B 增量合计：新增 1 张表（task_handoffs）；
-- 新增后 schema.sql 共 47 张表（46 + 1）。

-- ============================================================================
-- 十五·补、学习与适应增量（LA-1，2026-12-20，additive）
-- ============================================================================
--   依据：docs/06-learning-adaptation-design.md §6.1 / §19.5 LA-02
--   迁移脚本见 database/migrations/2026-12-20_learning_memory_utility.sql
--   （回滚脚本同目录 2026-12-20_learning_memory_utility_rollback.sql）。
--   旧行 utility_score 由 DEFAULT 0.500 回填，不迁移历史数据。
ALTER TABLE agent_memories
  ADD COLUMN utility_score DECIMAL(4,3) NOT NULL DEFAULT 0.500
    COMMENT '记忆效用分 [0,1]，0.5=中性（LA-1）',
  ADD COLUMN use_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '被召回进入上下文的次数（LA-1）',
  ADD COLUMN last_used_at DATETIME DEFAULT NULL
    COMMENT '最近一次被使用时间（LA-1）',
  ADD COLUMN confirm_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务正向确认次数（LA-1）',
  ADD COLUMN contradict_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务反向/纠正次数（LA-1）';

ALTER TABLE global_memories
  ADD COLUMN utility_score DECIMAL(4,3) NOT NULL DEFAULT 0.500
    COMMENT '记忆效用分 [0,1]，0.5=中性（LA-1）',
  ADD COLUMN use_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '被召回进入上下文的次数（LA-1）',
  ADD COLUMN last_used_at DATETIME DEFAULT NULL
    COMMENT '最近一次被使用时间（LA-1）',
  ADD COLUMN confirm_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务正向确认次数（LA-1）',
  ADD COLUMN contradict_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务反向/纠正次数（LA-1）';

DROP TABLE IF EXISTS memory_feedback;
CREATE TABLE memory_feedback (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id        BIGINT UNSIGNED NOT NULL,
  task_id        BIGINT UNSIGNED NOT NULL,
  run_id         CHAR(36)     DEFAULT NULL,
  agent_id       BIGINT UNSIGNED DEFAULT NULL,
  memory_type    VARCHAR(20)  NOT NULL COMMENT 'agent_memory/global_memory',
  memory_id      BIGINT UNSIGNED NOT NULL,
  `signal`       VARCHAR(32)  NOT NULL COMMENT '见 docs/06-learning-adaptation-design.md §5.1 枚举（保留字需反引号）',
  delta          DECIMAL(4,3) NOT NULL COMMENT '本模块计算并应用后的 delta（审计用）',
  utility_after  DECIMAL(4,3) DEFAULT NULL COMMENT '应用后效用分快照',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_feedback_once (task_id, memory_type, memory_id, `signal`),
  KEY idx_memory_feedback_memory (memory_type, memory_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='记忆反馈审计账本（只追加）';

-- 学习适应增量合计：新增 1 张表（memory_feedback）、两表各 +5 列。

-- LA-2 / LA-07：MySQL 8 FULLTEXT ngram 索引（混合检索第 2 路；迁移 2026-12-20_learning_memory_fts.sql）
ALTER TABLE agent_memories
  ADD FULLTEXT KEY ft_agent_memories_content (content) WITH PARSER ngram;

ALTER TABLE global_memories
  ADD FULLTEXT KEY ft_global_memories_content (content) WITH PARSER ngram;

-- LA-13：分组（项目）多文件夹（迁移 2026-12-21_project_folders.sql）
ALTER TABLE projects
  ADD COLUMN folders JSON DEFAULT NULL
    COMMENT '关联文件夹集合：[{"path":"C:/...","primary":true},...]；NULL=旧数据按 workspace_path 视为唯一主文件夹（LA-13）',
  ADD COLUMN folders_version INT NOT NULL DEFAULT 0
    COMMENT '文件夹集合版本；每次变更 +1（LA-13 迁移审计）';

ALTER TABLE sessions
  ADD COLUMN extra_workspace_paths JSON DEFAULT NULL
    COMMENT '会话创建/迁移时继承的非主文件夹快照；NULL=无（LA-13）';

-- LA-3 / LA-12：技能草案待审核表（迁移 2026-12-20_learning_skill_drafts.sql）
DROP TABLE IF EXISTS skill_drafts;
CREATE TABLE skill_drafts (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id           BIGINT UNSIGNED NOT NULL,
  agent_id          BIGINT UNSIGNED NOT NULL,
  name              VARCHAR(80)     NOT NULL,
  description       VARCHAR(500)    NOT NULL,
  trigger_text      VARCHAR(500)    DEFAULT NULL,
  workflow          TEXT            NOT NULL,
  constraints       TEXT            DEFAULT NULL,
  required_tools    JSON            DEFAULT NULL,
  evidence_task_ids JSON            NOT NULL COMMENT '来源任务 ID 数组（≥1）',
  status            VARCHAR(16)     NOT NULL DEFAULT 'pending'
                    COMMENT 'pending/approved/rejected/superseded',
  approved_skill_id BIGINT UNSIGNED DEFAULT NULL COMMENT '采纳后生成的 skills.id',
  reviewed_by       BIGINT UNSIGNED DEFAULT NULL,
  reviewed_at       DATETIME        DEFAULT NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_skill_drafts_user_status (user_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='程序性经验（技能草案）待审核表';

-- LA-13：记忆实体关系表（迁移 2026-12-22_memory_relations.sql）
DROP TABLE IF EXISTS memory_relations;
CREATE TABLE memory_relations (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id            BIGINT UNSIGNED NOT NULL,
  agent_id           BIGINT UNSIGNED NOT NULL,
  subject            VARCHAR(120)    NOT NULL COMMENT '主语实体',
  relation           VARCHAR(60)     NOT NULL COMMENT '关系词',
  object             VARCHAR(120)    NOT NULL COMMENT '宾语实体',
  source_memory_type VARCHAR(20)     NOT NULL COMMENT 'agent_memory/global_memory',
  source_memory_id   BIGINT UNSIGNED NOT NULL COMMENT '来源记忆 ID（agent_memories.id 或 global_memories.id）',
  confidence         DECIMAL(4,3)    NOT NULL DEFAULT 0.500 COMMENT '关系置信度 [0,1]',
  created_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_relations_source_triple
    (user_id, agent_id, source_memory_type, source_memory_id, subject, relation, object),
  KEY idx_memory_relations_user_agent_source (user_id, agent_id, source_memory_type, source_memory_id),
  KEY idx_memory_relations_user_agent_subject (user_id, agent_id, subject),
  KEY idx_memory_relations_user_agent_object (user_id, agent_id, object)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='记忆实体关系表（LA-13 可选图谱；1 跳召回第 3 路，Java 唯一读写）';

-- ============================================================================
-- 十二、本脚本创建的 MySQL 表清单（原始 17 张；M1/P2.5/P2.6/P4.5 增量见各增量小节）
-- ============================================================================
--   业务域（6 张）
--     1.  users              用户表（手机号必填 + 邮箱可选；软注销：is_deleted + deleted_at）
--     1.1 verification_codes 验证码表（短信/邮箱通用，注册/登录/重置密码/绑定邮箱）
--     2.  api_keys           API 密钥管理表
--     3.  user_settings      用户设置表（与 users 一对一）
--     4.  outputs            产出文件表（软删除：is_deleted）
--     5.  notifications      消息通知表
--   Agent 配置域（3 张）
--     6.  agent_configs      智能体配置表（软删除：is_deleted + 回收站 expire_at）
--     7.  skills             内置技能定义表
--     8.  agent_skills       Agent 技能关联表（多对多）
--   Agent 运行域（4 张）
--     9.  tasks              任务记录表
--     10. task_steps         任务执行步骤表
--     11. task_snapshots     任务快照表（复原用，P1 引入）
--     12. conversation_logs  对话日志表
--   记忆域（3 张）
--     13. global_memories    全局长期记忆表（共享+长期，本表不含 agent_id）
--     14. agent_memories     私有长期记忆表（私有+长期，Python 直连）
--     15. memory_vectors     向量记忆索引表（ChromaDB 元数据映射，Python 直连）
--     15.1 memory_vector_sync 共享记忆向量同步箱（CLC-R1 / W0-A；Java 单写，只存坐标不存正文）
--   系统域（1 张）
--     16. system_logs        系统日志表
--   上传域（增量）
--     17. uploaded_files     用户上传附件表（P2.6 引入，Java 直连）
--   P4.5 增量（2 张）
--     18. sessions           会话表（P4.5 引入，Java 直连）
--     19. scheduled_tasks    定时任务表（2026-10-24 迁移回写，Java 直连）
--   --------------------------------------------------------------
--   合计：原始 17 张表（外键约束 28 个）；另含 M1/P2.5/P2.6/P4.5 增量表
--     （workspaces / agent_messages / work_reports / llm_usage / device_authorizations / uploaded_files /
--       sessions / scheduled_tasks）。当前 schema.sql 共 **25 张表**。
--   全部外键约束由 ALTER TABLE 统一添加；索引/唯一键若干（随表定义内联）。
--
--   数据库访问边界（依据 架构决策记录.md 六、数据归属）：
--     - Java 直连：除 agent_memories、memory_vectors 之外的全部表
--     - Python 直连：仅 agent_memories、memory_vectors 两张表
--     - Agent 实时状态不入 MySQL，仅 agent_configs.status 做启停持久化
--
-- ============================================================================
-- 十三、Redis 键规范（不属于 MySQL 结构，仅在此备注，切勿在本脚本中建表）
-- ============================================================================
--   agent:status:{user_id}:{agent_id}    Hash    无 TTL      Agent 实时状态（status/task_id/progress/message）
--   task:progress:{user_id}:{task_id}    Hash    任务结束删除 任务实时进度
--   session:global:{user_id}             Hash    30 分钟     全局短期记忆（共享+短期，跨 Agent 上下文）
--   agent:heartbeat:{agent_id}           String  约 30 秒    Agent 存活心跳
--
--   说明：上述键由 Python 写入、Java/Python 读取，存储在 Redis（RedisStack），
--         与本文件定义的 MySQL 表结构完全独立，不产生任何 DDL。
--   ChromaDB 向量数据存放于本地目录 ./data/chroma_db，按 user_{user_id}_global、
--         user_{user_id}_agent_{agent_id}、user_{user_id}_summary 划分 collection，
--         同样不属于 MySQL 结构；MySQL 侧仅由 memory_vectors 表记录映射关系。
-- ============================================================================
-- 脚本结束（schema.sql）
-- ============================================================================
