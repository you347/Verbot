-- ============================================================================
-- 迁移脚本：workspaces 独立工作区表（多工作区隔离）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 内容：新增独立 workspaces 表，并为 agent_configs.workspace_id 补物理外键
--       →workspaces.id (ON DELETE SET NULL)。只增不改，向后兼容。
-- 前置：agent_configs.workspace_id 列已由 2026-10-14_m1_increment.sql 添加。
-- 注意：MySQL 8 不支持 ADD CONSTRAINT IF NOT EXISTS —— 本脚本**只能执行一次**；
--       重复执行会在 CREATE TABLE / ADD CONSTRAINT 处报已存在，属预期。
-- 回滚：见文件末尾注释（全部为新增，可直接 DROP 外键 + DROP 表）。
-- 生成：2026-10-15
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 1. workspaces — 工作区表（多工作区隔离的最小实现）
CREATE TABLE IF NOT EXISTS workspaces (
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

-- 2. 外键：workspaces.user_id → users.id
ALTER TABLE workspaces
  ADD CONSTRAINT fk_workspaces_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- 3. 外键：agent_configs.workspace_id → workspaces.id（删除工作区仅置空 Agent 归属）
ALTER TABLE agent_configs
  ADD CONSTRAINT fk_agent_configs_workspace_id FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE SET NULL;

-- ============================================================================
-- 回滚（如需）：workspaces 全部为新增，可直接执行以下语句恢复
-- ----------------------------------------------------------------------------
-- ALTER TABLE agent_configs DROP FOREIGN KEY fk_agent_configs_workspace_id;
-- DROP TABLE IF EXISTS workspaces;
-- ============================================================================