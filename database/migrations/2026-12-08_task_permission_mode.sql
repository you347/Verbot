SET NAMES utf8mb4;

-- 2026-12-08: 任务级权限模式持久化
-- 之前 permission_mode 只写 Redis（TTL 30d），TaskDetail 也不返回，导致重新打开任务时
-- 前端拿不到用户当时选择的权限模式。这里补一份 DB 持久化；旧任务保持 NULL，
-- 读取时回退 Redis（兼容 30 天内旧数据），再回退全局默认。
ALTER TABLE tasks
  ADD COLUMN permission_mode VARCHAR(20) DEFAULT NULL
    COMMENT '任务级权限模式：read_only/workspace_write/auto/danger_full_access；NULL=旧任务/未指定'
    AFTER command_mode;