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
