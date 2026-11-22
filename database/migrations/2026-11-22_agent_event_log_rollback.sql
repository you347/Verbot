-- ============================================================================
-- WB-3b · AG-6 事件日志增量迁移的回滚脚本（仅演练库使用）
-- ============================================================================
-- 重要：
--   1) 生产回滚优先「逻辑回滚」：关闭 eventlog.write.* 与读端点，保留新列/新表，
--      旧代码路径继续工作（旧 INSERT 不写新列）。生产禁止执行本破坏性脚本。
--   2) 本脚本只在演练库、且确认没有 canonical 新数据（schema_version>=1 的行）时执行：
--        SELECT COUNT(*) FROM task_events WHERE schema_version >= 1;  -- 必须为 0
--        SELECT COUNT(*) FROM task_event_streams;                    -- 必须为 0
--   3) 先删唯一键，再删列，最后删计数器表；顺序不可颠倒。
-- ============================================================================

ALTER TABLE task_events DROP INDEX uk_task_events_stream_seq;
ALTER TABLE task_events DROP INDEX uk_task_events_event_id;

ALTER TABLE task_events
  DROP COLUMN occurred_at,
  DROP COLUMN schema_version,
  DROP COLUMN correlation_id,
  DROP COLUMN agent_id,
  DROP COLUMN user_id,
  DROP COLUMN session_id,
  DROP COLUMN stream_seq,
  DROP COLUMN stream_id,
  DROP COLUMN event_id;

DROP TABLE IF EXISTS task_event_streams;