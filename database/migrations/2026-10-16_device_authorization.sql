-- ============================================================================
-- 迁移脚本：device_authorizations 设备授权码表（网页端登录 → 授权同步到本地）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 内容：新增 device_authorizations 表 + 外键 →users.id (ON DELETE CASCADE)。
--       只增不改，向后兼容，不影响既有表。
-- 机制：RFC 8628 设备码流 —— 本地客户端申请设备码（device_code/user_code），
--       用户在网页端登录后确认授权（绑定 user_id），本地轮询领取 JWT Token。
-- 注意：MySQL 8 不支持 ADD CONSTRAINT IF NOT EXISTS —— 本脚本**只能执行一次**；
--       重复执行会在 CREATE TABLE / ADD CONSTRAINT 处报已存在，属预期。
-- 回滚：见文件末尾注释（全部为新增，可直接 DROP 外键 + DROP 表）。
-- 生成：2026-10-16
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 1. device_authorizations — 设备授权码表
CREATE TABLE IF NOT EXISTS device_authorizations (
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

-- 2. 外键：device_authorizations.user_id → users.id
ALTER TABLE device_authorizations
  ADD CONSTRAINT fk_device_authorizations_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- ============================================================================
-- 回滚（如需）：device_authorizations 全部为新增，可直接执行以下语句恢复
-- ----------------------------------------------------------------------------
-- ALTER TABLE device_authorizations DROP FOREIGN KEY fk_device_authorizations_user_id;
-- DROP TABLE IF EXISTS device_authorizations;
-- ============================================================================