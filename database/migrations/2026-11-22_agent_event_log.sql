-- ============================================================================
-- WB-3b · AG-6 事件日志（canonical envelope）增量迁移
-- ============================================================================
-- 日期   ：2026-11-22
-- 依据   ：doc/电子规划/ag/design/AG-6-事件日志与投影.md §4.4 / §9
--          doc/电子规划/ag/report/WB-3a-决策包.md（D1-D9 签字版，§5）
-- 范围（只增不改）：
--   1) task_events 增 9 个列：event_id/stream_id/stream_seq/session_id/user_id/
--      agent_id/correlation_id/schema_version/occurred_at（全部可空或有默认值，
--      旧 INSERT 只写原有 5 列仍然工作）；
--   2) 新增 task_event_streams（per-stream seq 计数器，不是第二份日志）；
--   3) 新增唯一键 uk_task_events_event_id / uk_task_events_stream_seq。
-- 明确不做（WB-3a §1.4 禁止清单）：
--   - 不改 task_id 可空性、不改 run_id/payload/actor/created_at/id 语义；
--   - 不 MODIFY event_type（保持 VARCHAR(32)）；
--   - 不把新列 NOT NULL 化（旧 writer 仍在时会导致 INSERT 失败）；
--   - 不回填 / UPDATE / DELETE 既有 task_events 行（legacy 行新列为 NULL）；
--   - 不建分区、不建触发器、不建物理外键、不删除任何索引。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在演练库备份后执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，请勿重复执行（重复执行会报
--     1060/1061，属预期保护，不会产生半套结构）；
--   - 建议先记录基线：SELECT COUNT(*) FROM task_events;
--     EXPLAIN <TaskDispatchQueueScanner.SCAN_SQL>，迁移后再对比。
-- 回滚：见同目录 2026-11-22_agent_event_log_rollback.sql（仅演练库使用）。
-- ============================================================================

-- 1) task_events additive 列（追加到表尾；MySQL 8 可为 INSTANT/INPLACE）
ALTER TABLE task_events
  ADD COLUMN event_id       VARCHAR(64)     DEFAULT NULL COMMENT '幂等键：evt-<sha256前32hex>；legacy/无稳定键的事件为 NULL',
  ADD COLUMN stream_id      VARCHAR(96)     DEFAULT NULL COMMENT '事件流：session:{session_id} / task:{task_id}',
  ADD COLUMN stream_seq     BIGINT          DEFAULT NULL COMMENT 'Java ingest 在事务内分配的 per-stream 单调序',
  ADD COLUMN session_id     VARCHAR(64)     DEFAULT NULL COMMENT '会话 ID（Java 反查 tasks，不采信回调自报）；legacy 为 NULL',
  ADD COLUMN user_id        BIGINT UNSIGNED DEFAULT NULL COMMENT '归属用户（Java 反查，不采信回调自报）',
  ADD COLUMN agent_id       BIGINT UNSIGNED DEFAULT NULL COMMENT '执行 Agent（Java 反查）',
  ADD COLUMN correlation_id VARCHAR(64)     DEFAULT NULL COMMENT '关联 ID：run_id/request_id/card_id/client_message_id',
  ADD COLUMN schema_version SMALLINT        NOT NULL DEFAULT 0 COMMENT '0=legacy/旧 INSERT；1=canonical v1（Java 显式写）',
  ADD COLUMN occurred_at    DATETIME(3)     DEFAULT NULL COMMENT '产生方时间；排序一律用 stream_seq';

-- 2) per-stream 计数器（唯一职责：在事务内分配单调 seq；不存事件正文）
CREATE TABLE IF NOT EXISTS task_event_streams (
  stream_id  VARCHAR(96) NOT NULL COMMENT '事件流：session:{session_id} / task:{task_id}',
  next_seq   BIGINT      NOT NULL DEFAULT 0 COMMENT '已分配的最大 seq；下一个事件取 next_seq+1',
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (stream_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='事件流序号分配器（非日志）';

-- 3) 唯一键（新列全为 NULL 的 legacy 行不参与唯一性冲突；MySQL 唯一索引对 NULL 不判重）
ALTER TABLE task_events
  ADD UNIQUE KEY uk_task_events_event_id (event_id),
  ADD UNIQUE KEY uk_task_events_stream_seq (stream_id, stream_seq);

-- 可选（未启用；需 EXPLAIN/压测证据后再单独立项）：
--   ALTER TABLE task_events ADD KEY idx_task_events_session (session_id, stream_seq);
--   ALTER TABLE task_events ADD KEY idx_task_events_task_type_id (task_id, event_type, id);