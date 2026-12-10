-- 2026-12-10 models：多模型管理（与 api_keys 解耦，一把 Key 可挂多个模型）
-- 口径：
--   1. models 为用户私有；api_key_id 归属同一用户，建后不可改；
--   2. agent_configs.model_id 为增量列（nullable），旧列 api_key_id/model_name 保留兼容；
--   3. 回填幂等：先按 api_keys 每行建一条默认模型，再按 agent 的 (api_key_id, model_name) 组合补建，
--      最后按 COALESCE(agent.model_name, key.model_name) 对齐 agent_configs.model_id。

CREATE TABLE IF NOT EXISTS models (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '模型ID，主键',
  user_id          BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  api_key_id       BIGINT UNSIGNED NOT NULL COMMENT '归属 API Key ID，外键→api_keys.id（建后不可改）',
  provider         VARCHAR(30)     NOT NULL COMMENT '模型提供商（建时从 API Key 复制）',
  model_name       VARCHAR(100)    NOT NULL COMMENT '传给 LLM 的真实模型名',
  display_name     VARCHAR(50)     NOT NULL COMMENT '界面展示名',
  base_url         VARCHAR(200)    DEFAULT NULL COMMENT 'API 基础 URL；NULL=继承 API Key',
  supports_vision  TINYINT         NOT NULL DEFAULT 0 COMMENT '是否支持图像输入：1=是 0=否',
  enable_thinking  TINYINT         NOT NULL DEFAULT 0 COMMENT 'chat/reasoning 档是否透传 thinking：1=是 0=否',
  is_active        TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：1=启用 0=停用',
  sort_order       INT             NOT NULL DEFAULT 0 COMMENT '输入条展示排序（小在前）',
  created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_models_user_key_model (user_id, api_key_id, model_name),
  KEY idx_models_user_active (user_id, is_active, sort_order),
  KEY idx_models_api_key_id (api_key_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户添加的模型表';

ALTER TABLE agent_configs
  ADD COLUMN model_id BIGINT UNSIGNED DEFAULT NULL
  COMMENT '绑定的模型 ID，外键→models.id（NULL=沿用旧 api_key/model_name 口径）'
  AFTER api_key_id;

CREATE INDEX idx_agent_configs_model_id ON agent_configs (model_id);

-- 兼容列加宽：models.model_name 支持 100 字符，同步写入 agent_configs.model_name 时不截断
ALTER TABLE agent_configs
  MODIFY COLUMN model_name VARCHAR(100) DEFAULT NULL
  COMMENT '覆盖 API Key 默认模型（可选；由 model_id 同步写入，兼容旧数据）';

-- 计量列加宽：llm_usage.model_name 记录 Python 上报的真实模型名（对齐 models 上限 100）
ALTER TABLE llm_usage
  MODIFY COLUMN model_name VARCHAR(100) NOT NULL
  COMMENT '模型名（如 qwen-plus；对齐 models.model_name 上限 100）';

-- 回填 1：每个 API Key 生成一条默认模型（display_name 用 Key 别名）
INSERT INTO models (user_id, api_key_id, provider, model_name, display_name, base_url, is_active)
SELECT k.user_id, k.id, k.provider, k.model_name, k.alias, k.base_url, k.is_active
FROM api_keys k
WHERE NOT EXISTS (
  SELECT 1 FROM models m
  WHERE m.user_id = k.user_id AND m.api_key_id = k.id AND m.model_name = k.model_name
);

-- 回填 2：Agent 覆盖了 model_name 且与 Key 默认模型不同的组合，补建模型
INSERT INTO models (user_id, api_key_id, provider, model_name, display_name, base_url, is_active)
SELECT DISTINCT a.user_id, a.api_key_id, k.provider, a.model_name, a.model_name, k.base_url, k.is_active
FROM agent_configs a
JOIN api_keys k ON k.id = a.api_key_id
WHERE a.model_name IS NOT NULL AND a.model_name <> ''
  AND NOT EXISTS (
    SELECT 1 FROM models m
    WHERE m.user_id = a.user_id AND m.api_key_id = a.api_key_id AND m.model_name = a.model_name
  );

-- 回填 3：Agent 绑定到对应模型
UPDATE agent_configs a
JOIN api_keys k ON k.id = a.api_key_id
JOIN models m
  ON m.user_id = a.user_id
 AND m.api_key_id = a.api_key_id
 AND m.model_name = COALESCE(NULLIF(a.model_name, ''), k.model_name)
SET a.model_id = m.id
WHERE a.model_id IS NULL;
