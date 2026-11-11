-- ----------------------------------------------------------------------------
-- 【位置说明 · 2026-11-06】本文件原在 database/ 根目录，已移入 migrations/。
--   docker-entrypoint-initdb.d 会按字典序执行根目录下所有 *.sql，而本文件以日期开头，
--   排在 schema.sql 之前 —— 全新数据卷初始化时 tasks 表尚未创建，ALTER 直接报 1146 并中断。
--   schema.sql 现已内含 pinned / is_deleted 两列及同名索引，本脚本仅用于历史库升级；
--   由 dev.ps1 的迁移登记表统一应用，遇到「对象已存在」按已应用对齐即可。
--   ★ database/ 根目录只保留 schema.sql 与 seed.sql，历史增量一律放本目录。
-- ----------------------------------------------------------------------------
-- 2026-10-17 · tasks 表增加「任务管理」字段（侧边栏右键菜单）
--
-- 背景：侧边栏需要支持「置顶 / 重命名 / 删除」。
--   1. pinned     —— 置顶标记（列表排序优先）
--   2. is_deleted —— 软删除标记（保留数据可追溯，列表过滤）
--
-- 兼容性：均为带默认值的新增列，对既有数据无影响（默认 0 = 未置顶 / 未删除）。
-- ----------------------------------------------------------------------------

ALTER TABLE tasks
  ADD COLUMN pinned TINYINT NOT NULL DEFAULT 0 COMMENT '是否置顶：0-否 1-是' AFTER retry_count,
  ADD COLUMN is_deleted TINYINT NOT NULL DEFAULT 0 COMMENT '软删除标记：0-正常 1-已删除' AFTER pinned;

-- 列表查询：按 (user_id, is_deleted) 过滤 + pinned/created_at 排序
ALTER TABLE tasks
  ADD KEY idx_tasks_user_deleted_pinned (user_id, is_deleted, pinned, created_at);
