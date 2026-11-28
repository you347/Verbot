-- ============================================================================
-- K-EVENT · Autonomy 审计流隔离（agent_events）
-- ============================================================================
-- 日期   ：2026-11-29
-- 依据   ：doc/电子规划/ag/cards/K-EVENT-AUDIT.md；
--          doc/电子规划/ag/cards/K-J1-GOALS.md、K-J2-INBOX-OUTBOX.md（哨兵 task_id=0 遗留）；
--          doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md §2（K-C 冻结表）
-- 问题：
--   K-J1/J2 把 goal_*/inbox_*/outbox_* 事件写入 task_events 的哨兵 task_id=0，
--   所有用户共享同一 stream（stream_id=task:0），既无用户隔离也无任务归属。
-- 范围（additive，只增不改）：
--   1) 新建 agent_events：Autonomy 审计事件独立表，按 user_id 隔离；
--   2) 索引按卡：(user_id, created_at)、(event_type, created_at)、(goal_id)；
--   3) 不建物理外键（与 agent_goals/agent_inbox/agent_outbox 同风格：归属只做逻辑校验）；
--   4) 不改 task_events / task_event_streams / 既有表与事件语义。
-- 字段语义要点：
--   - user_id：归属用户ID（JWT / 内部请求 user_id），审计流的隔离维度；
--   - event_type：canonical 事件名，必须已在 EventRegistry 登记（VARCHAR(32) 同口径）；
--   - goal_id/inbox_id/outbox_id：逻辑关联 agent_goals/agent_inbox/agent_outbox，均可空；
--   - payload_json：短载荷，只允许 id/枚举/版本/计数/短码；正文留在
--     agent_inbox.payload_json / agent_outbox.body，禁止写入本表；
--   - semantic_key：稳定语义键（与 canonical-events.yaml 模板同口径）；同一 user_id 下
--     同一 (event_type, semantic_key) 的重复投递由 AgentEventStore 读旧行吸收，
--     不新增行（不建唯一索引：卡只定义三个普通索引，幂等由写入方同事务保证）；
--   - created_at：事件发生时间（服务端时钟）。
-- 明确不做：
--   - 不迁移历史 task_id=0 事件（K-J1/J2 未提交，历史行仅测试库残留）；
--   - 不改 task_events 结构、不加审计读接口、不做 Python/前端改动。
-- 幂等：
--   - CREATE TABLE IF NOT EXISTS + 索引内联在建表语句中：重复执行不报错、不产生半套结构；
--   - 新表 additive，不触碰既有行。
-- 执行纪律：
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 执行前无需备份（只新增表）；执行后可用下方「校验」段核对；
--   - 回滚：见同目录 2026-11-29_agent_events_rollback.sql（仅删本迁移一表，人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) agent_events：Autonomy 审计事件（按 user_id 隔离）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_events (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '审计事件ID，主键',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（隔离维度；逻辑关联 users.id）',
  event_type    VARCHAR(32)     NOT NULL COMMENT 'canonical 事件名（必须已登记 EventRegistry）',
  goal_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '关联目标ID（逻辑关联 agent_goals.id；可空）',
  inbox_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '关联收件箱行ID（逻辑关联 agent_inbox.id；可空）',
  outbox_id     BIGINT UNSIGNED DEFAULT NULL COMMENT '关联投递行ID（逻辑关联 agent_outbox.id；可空）',
  payload_json  JSON            DEFAULT NULL COMMENT '短载荷（只含 id/枚举/版本/计数/短码；禁止正文）',
  semantic_key  VARCHAR(191)    DEFAULT NULL COMMENT '稳定语义键（同用户同 event_type+semantic_key 重复投递吸收）',
  created_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '事件发生时间（服务端时钟）',
  PRIMARY KEY (id),
  KEY idx_agent_events_user_created (user_id, created_at),
  KEY idx_agent_events_type_created (event_type, created_at),
  KEY idx_agent_events_goal (goal_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Autonomy 审计事件（K-EVENT；按 user_id 隔离，不再写 task_events.task_id=0）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表与索引：
-- SHOW CREATE TABLE agent_events\G
-- 2) 索引齐备（应 4 行：PRIMARY + 3 个二级索引）：
-- SELECT index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index)
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'agent_events'
--  GROUP BY index_name;
-- 3) 表数（不含 schema_migrations；应为 44）：
-- SELECT COUNT(*) FROM information_schema.tables
--  WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE'
--    AND table_name <> 'schema_migrations';
-- 4) 幂等复核：整段脚本再执行一次不报错，表结构不变。