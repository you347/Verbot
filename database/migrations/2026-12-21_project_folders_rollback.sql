-- ============================================================================
-- LA-13 · 分组多文件夹回滚
-- ============================================================================
-- 日期   ：2026-12-21
-- 依据   ：docs/06-learning-adaptation-design.md §18 / §19.6 LA-13
-- 范围：仅撤销 2026-12-21_project_folders.sql 的 3 个新增列。
-- 注意：
--   - 回滚会丢失 folders / folders_version / extra_workspace_paths 数据（不可恢复）；
--   - 回滚后 Java/Python 多文件夹代码须同步回退（否则会报 Unknown column）；
--   - 本脚本只能执行一次（重复执行报 1091，属预期保护）。
-- ============================================================================

ALTER TABLE sessions
  DROP COLUMN extra_workspace_paths;

ALTER TABLE projects
  DROP COLUMN folders_version,
  DROP COLUMN folders;
