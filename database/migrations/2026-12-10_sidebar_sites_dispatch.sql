-- 2026-12-10 右侧栏增强：deployed_sites（工作区静态站点发布）+ integration_dispatches（Kwey/DayMind 派发记录）
-- 口径：
--   1. deployed_sites 只登记「哪个任务的哪个目录」以 token 对外只读服务，不复制文件；
--      workspace_path 为发布时快照，任务后续变更不影响已发布站点；token 全局唯一。
--   2. integration_dispatches 记录从会话派发到外部生态（kwey/daymind）的请求与状态；
--      status 由 Java 轮询 DayMind 后更新（kwey 无任务模型，保持 created）。
--   3. 两表均软删除（is_deleted），不建物理外键。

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
