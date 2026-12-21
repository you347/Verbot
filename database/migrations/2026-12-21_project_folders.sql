-- ============================================================================
-- LA-13 · 分组（项目）多文件夹：projects.folders / folders_version + sessions.extra_workspace_paths
-- ============================================================================
-- 日期   ：2026-12-21
-- 依据   ：docs/06-learning-adaptation-design.md §18 / §17 D8 / §19.6 LA-13
-- 范围（只增不改，additive）：
--   1) projects.folders JSON NULL：关联文件夹集合 [{"path":"...","primary":true},...]；
--      NULL = 旧数据按 workspace_path 视为唯一主文件夹；
--   2) projects.folders_version INT NOT NULL DEFAULT 0：每次文件夹集合变更 +1（审计）；
--   3) sessions.extra_workspace_paths JSON NULL：会话创建/迁移时继承的非主文件夹快照。
-- 不变式（由 Java/Python 校验）：
--   - 主文件夹恰好 1 个且镜像 projects.workspace_path；
--   - 不允许重复路径；集合非空；文件夹数上限默认 8；
--   - 每个路径绝对、存在、经 WorkspacePathResolver / WorkspacePathGuard 校验；
--   - 删除分组不删除本地文件；sessions.workspace_path 不可变（本迁移仅提供受控例外字段）。
-- 执行纪律：MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，本脚本只能执行一次
--   （重复执行报 1060，属预期保护）；回滚见 2026-12-21_project_folders_rollback.sql。
-- ============================================================================

ALTER TABLE projects
  ADD COLUMN folders JSON DEFAULT NULL
    COMMENT '关联文件夹集合：[{"path":"C:/...","primary":true},...]；NULL=旧数据按 workspace_path 视为唯一主文件夹（LA-13）'
    AFTER workspace_path,
  ADD COLUMN folders_version INT NOT NULL DEFAULT 0
    COMMENT '文件夹集合版本；每次变更 +1（LA-13 迁移审计）'
    AFTER folders;

ALTER TABLE sessions
  ADD COLUMN extra_workspace_paths JSON DEFAULT NULL
    COMMENT '会话创建/迁移时继承的非主文件夹快照；NULL=无（LA-13）'
    AFTER workspace_path;
