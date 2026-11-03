-- ============================================================================
-- 2026-11-03 P4.5 S1：会话一等实体（sessions + conversation_logs.session_id）
-- 依据：doc/电子规划/p4/P4.5-会话模型设计.md §4 / §9
-- 约束：只增不改；可重复执行；预检失败必须中止（SIGNAL SQLSTATE 45000）。
-- 执行：mysql -uroot -p < 2026-11-03_p4_5_sessions.sql
-- ============================================================================

-- 0. 预检：同一 session_id 不得跨用户；每个 Session 必须有顶层 Task
DROP PROCEDURE IF EXISTS p4_5_precheck;
DELIMITER $$
CREATE PROCEDURE p4_5_precheck()
BEGIN
  DECLARE dup_users INT DEFAULT 0;
  DECLARE no_top INT DEFAULT 0;

  SELECT COUNT(*) INTO dup_users
  FROM (
    SELECT session_id
    FROM tasks
    WHERE session_id IS NOT NULL
    GROUP BY session_id
    HAVING COUNT(DISTINCT user_id) > 1
  ) d;

  IF dup_users > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'P4.5 precheck failed: session_id belongs to multiple users';
  END IF;

  SELECT COUNT(*) INTO no_top
  FROM (
    SELECT t.session_id
    FROM tasks t
    WHERE t.session_id IS NOT NULL
      AND NOT EXISTS (
        SELECT 1 FROM tasks p
        WHERE p.session_id = t.session_id AND p.parent_task_id IS NULL
      )
    GROUP BY t.session_id
  ) x;

  IF no_top > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'P4.5 precheck failed: session has no top-level task';
  END IF;
END$$
DELIMITER ;

CALL p4_5_precheck();
DROP PROCEDURE p4_5_precheck;

-- 1. sessions 表（与 schema.sql 的 11.1 保持一致）
CREATE TABLE IF NOT EXISTS sessions (
  session_id      VARCHAR(64)     NOT NULL COMMENT '会话标识，主键；UUID 或 legacy-<task_id>',
  user_id         BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID',
  agent_id        BIGINT UNSIGNED NOT NULL COMMENT '会话绑定的 Agent ID（创建后不可变）',
  workspace_path  VARCHAR(500)    NOT NULL COMMENT '会话绑定的工作区（创建后不可变）',
  title           VARCHAR(200)    NOT NULL COMMENT '会话标题（首条消息生成，可 PATCH 重命名）',
  status          VARCHAR(20)     NOT NULL DEFAULT 'active' COMMENT '会话状态：active/archived',
  pinned          TINYINT         NOT NULL DEFAULT 0 COMMENT '置顶：0-否 1-是',
  last_task_id    BIGINT UNSIGNED DEFAULT NULL COMMENT '最近一条顶层任务ID（不含子任务）',
  task_count      INT             NOT NULL DEFAULT 0 COMMENT '顶层任务数（轮次）',
  message_count   INT             NOT NULL DEFAULT 0 COMMENT '会话消息数（含子任务消息）',
  last_message_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '最近一条消息时间（列表排序）',
  is_deleted      TINYINT         NOT NULL DEFAULT 0 COMMENT '软删除：0-正常 1-已删除',
  deleted_at      DATETIME        DEFAULT NULL COMMENT '软删除时间',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (session_id),
  KEY idx_sessions_user_list (user_id, is_deleted, status, pinned, last_message_at),
  KEY idx_sessions_user_agent (user_id, agent_id, is_deleted, last_message_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话表（P4.5）';

-- 2. conversation_logs.session_id（幂等增列 + 索引）
SET @has_session_col := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'conversation_logs'
    AND COLUMN_NAME = 'session_id'
);
SET @ddl := IF(
  @has_session_col = 0,
  'ALTER TABLE conversation_logs ADD COLUMN session_id VARCHAR(64) DEFAULT NULL COMMENT ''会话标识，与 tasks.session_id 同值；新写入必须非空（P4.5）'' AFTER task_id',
  'SELECT 1'
);
PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @has_session_idx := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'conversation_logs'
    AND INDEX_NAME = 'idx_conversation_logs_session_id'
);
SET @ddl := IF(
  @has_session_idx = 0,
  'CREATE INDEX idx_conversation_logs_session_id ON conversation_logs (session_id, id)',
  'SELECT 1'
);
PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 3. 补齐孤立 session_id（历史独立任务 -> legacy-<id>）
UPDATE tasks
SET session_id = CONCAT('legacy-', id)
WHERE session_id IS NULL;

-- 4. 回填 conversation_logs.session_id（task_id 为空的历史纯聊天保持 NULL）
UPDATE conversation_logs cl
JOIN tasks t ON t.id = cl.task_id
SET cl.session_id = t.session_id
WHERE cl.session_id IS NULL AND t.session_id IS NOT NULL;

-- 5. 建 Session 行：每个 Session 取最新顶层 Task 的 agent/workspace/last_task，
--    标题取最早顶层 Task 的 title；ON DUPLICATE 不覆盖已改标题。
INSERT INTO sessions (
  session_id, user_id, agent_id, workspace_path, title, status, pinned,
  last_task_id, task_count, message_count, last_message_at, is_deleted,
  created_at, updated_at
)
SELECT
  t.session_id,
  t.user_id,
  t.agent_id,
  t.workspace_path,
  COALESCE(
    (SELECT t_first.title FROM tasks t_first
     WHERE t_first.session_id = t.session_id
       AND t_first.user_id = t.user_id
       AND t_first.parent_task_id IS NULL
     ORDER BY t_first.created_at, t_first.id LIMIT 1),
    CONCAT('会话 ', t.session_id)
  ),
  'active',
  t.pinned,
  t.id,
  1,
  0,
  t.created_at,
  0,
  (SELECT MIN(t_min.created_at) FROM tasks t_min
   WHERE t_min.session_id = t.session_id AND t_min.user_id = t.user_id),
  t.updated_at
FROM tasks t
WHERE t.session_id IS NOT NULL
  AND t.parent_task_id IS NULL
  AND NOT EXISTS (
    SELECT 1 FROM tasks t2
    WHERE t2.session_id = t.session_id
      AND t2.parent_task_id IS NULL
      AND (t2.created_at > t.created_at
           OR (t2.created_at = t.created_at AND t2.id > t.id))
  )
ON DUPLICATE KEY UPDATE
  agent_id = VALUES(agent_id),
  workspace_path = VALUES(workspace_path),
  last_task_id = VALUES(last_task_id),
  updated_at = GREATEST(sessions.updated_at, VALUES(updated_at));

-- 6. 重算派生字段（幂等）
UPDATE sessions s
SET
  task_count = (
    SELECT COUNT(*) FROM tasks t
    WHERE t.session_id = s.session_id
      AND t.user_id = s.user_id
      AND t.parent_task_id IS NULL
      AND t.is_deleted = 0
  ),
  message_count = (
    SELECT COUNT(*) FROM conversation_logs cl
    WHERE cl.session_id = s.session_id
  ),
  last_message_at = COALESCE(
    (SELECT MAX(cl.created_at) FROM conversation_logs cl
     WHERE cl.session_id = s.session_id),
    s.created_at
  ),
  is_deleted = CASE WHEN (
    SELECT COUNT(*) FROM tasks t
    WHERE t.session_id = s.session_id
      AND t.user_id = s.user_id
      AND t.parent_task_id IS NULL
      AND t.is_deleted = 0
  ) = 0 THEN 1 ELSE 0 END;

-- 7. 重算 last_task_id（顶层、未删）；没有可展示顶层任务时置 NULL
UPDATE sessions s
JOIN (
  SELECT session_id, MAX(id) AS latest_id
  FROM tasks
  WHERE parent_task_id IS NULL AND is_deleted = 0
  GROUP BY session_id
) l ON l.session_id = s.session_id
SET s.last_task_id = l.latest_id;

UPDATE sessions s
SET s.last_task_id = NULL
WHERE NOT EXISTS (
  SELECT 1 FROM tasks t
  WHERE t.session_id = s.session_id
    AND t.parent_task_id IS NULL
    AND t.is_deleted = 0
);

-- 8. 验收查询（输出应全部为 0 / 行数一致）
SELECT 'tasks_null_session' AS check_name,
       COUNT(*) AS value
FROM tasks
WHERE session_id IS NULL;

SELECT 'conversation_task_without_session' AS check_name,
       COUNT(*) AS value
FROM conversation_logs
WHERE task_id IS NOT NULL AND session_id IS NULL;

SELECT 'session_rows' AS check_name,
       (SELECT COUNT(*) FROM sessions) AS value,
       (SELECT COUNT(DISTINCT session_id) FROM tasks) AS expected;

SELECT 'session_multi_user' AS check_name,
       COUNT(*) AS value
FROM (
  SELECT session_id
  FROM sessions
  GROUP BY session_id
  HAVING COUNT(DISTINCT user_id) > 1
) d;

SELECT 'session_without_top_task' AS check_name,
       COUNT(*) AS value
FROM sessions s
WHERE NOT EXISTS (
  SELECT 1 FROM tasks t
  WHERE t.session_id = s.session_id
    AND t.parent_task_id IS NULL
);

-- 9. 完成提示
SELECT 'P4.5 S1 migration applied' AS result;
