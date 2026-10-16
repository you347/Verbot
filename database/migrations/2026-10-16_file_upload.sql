-- ============================================================================
-- 迁移脚本：uploaded_files 用户上传附件表（任务附件文件上传）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 内容：新增 uploaded_files 表 + 外键 →users.id (ON DELETE CASCADE)。
--       只增不改，向后兼容，不影响既有表。
-- 用途：用户在工作台上传附件 → Java 落盘到本地目录（verbot.file.upload-dir）
--       并登记本表 → 返回服务端绝对路径，供任务 attachments(type=file, path) 引用。
-- 注意：MySQL 8 不支持 ADD CONSTRAINT IF NOT EXISTS —— 本脚本**只能执行一次**；
--       重复执行会在 CREATE TABLE / ADD CONSTRAINT 处报已存在，属预期。
-- 回滚：见文件末尾注释（全部为新增，可直接 DROP 外键 + DROP 表）。
-- 生成：2026-10-16
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 1. uploaded_files — 用户上传附件表
CREATE TABLE IF NOT EXISTS uploaded_files (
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

-- 2. 外键：uploaded_files.user_id → users.id
ALTER TABLE uploaded_files
  ADD CONSTRAINT fk_uploaded_files_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE;

-- ============================================================================
-- 回滚（如需）：uploaded_files 全部为新增，可直接执行以下语句恢复
-- ----------------------------------------------------------------------------
-- ALTER TABLE uploaded_files DROP FOREIGN KEY fk_uploaded_files_user_id;
-- DROP TABLE IF EXISTS uploaded_files;
-- ============================================================================