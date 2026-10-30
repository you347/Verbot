-- ============================================================================
-- 2026-10-28 会话标识：同一聊天区的多轮任务共用一个 session_id
-- 说明：一个 session = 侧边栏里的一行（前端取 key = session_id ?? id）。
--       session_id 为空的独立任务前端会退化成按 id 成行，所以这里把历史数据
--       回填成 legacy-<id>，让「一行 = 一个会话」从第一天起就是真数据。
-- ============================================================================

ALTER TABLE tasks
  ADD COLUMN session_id VARCHAR(64) DEFAULT NULL
    COMMENT '会话标识：同一聊天区的多轮任务共用；NULL=独立任务（前端按 id 退化）' AFTER id;

CREATE INDEX idx_tasks_session ON tasks (session_id, created_at);

UPDATE tasks SET session_id = CONCAT('legacy-', id) WHERE session_id IS NULL;