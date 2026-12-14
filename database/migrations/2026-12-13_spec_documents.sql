-- ============================================================================
-- 2026-12-13 规格文档（右栏「规格文档」面板 · Kiro 风格：需求 / 设计 / 任务）
-- 语义：一份规格文档只属于一个用户；三段正文为可空 Markdown，允许空字符串
--   （先列需求、设计与任务随后补），后端不做段落派生。
-- 口径：列表按 updated_at 倒序，故建 (user_id, updated_at) 联合索引；不建物理外键。
-- 回滚脚本同目录：2026-12-13_spec_documents_rollback.sql
-- ============================================================================

CREATE TABLE IF NOT EXISTS spec_documents (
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
