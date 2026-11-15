-- P5/B10：多 Java 实例任务并发槽（DB 行级许可）
--   原 TaskDispatchLimiter 使用进程内 Semaphore，多实例下上限被放大为实例数倍，
--   且跨实例 stop 无法释放持槽实例的许可。改为 task_slots 行级租约：
--   - 占槽：事务内 INSERT（task_id 主键幂等）+ COUNT 全局/单用户上限，超限回滚；
--   - 释放：DELETE（affectedRows=0 即 no-op，可跨实例释放）；
--   - 崩溃回收：实例定期刷新 heartbeat_at，TTL 过期且无 active run 的行由任一实例回收。
--
--   task_slot_scopes 是跨实例串行化锚点：仅靠 INSERT+COUNT 在 RR 隔离下会因写偏斜超卖，
--   占槽事务先对 global 行做 SELECT ... FOR UPDATE，再 INSERT/COUNT，保证计数与插入原子。
--   本表不建物理外键（与 P5 其它表一致，一致性由 Java 事务保证）。

CREATE TABLE IF NOT EXISTS task_slots (
  task_id      BIGINT UNSIGNED NOT NULL COMMENT '任务ID（一个任务最多持 1 槽）',
  user_id      BIGINT UNSIGNED NOT NULL COMMENT '占槽用户ID（单用户上限统计口径）',
  instance_id  VARCHAR(64)     NOT NULL COMMENT '持有槽的 Java 实例标识',
  acquired_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '占槽时间',
  heartbeat_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '实例心跳；超过 TTL 且无 active run 视为孤儿',
  PRIMARY KEY (task_id),
  KEY idx_task_slots_user (user_id),
  KEY idx_task_slots_instance (instance_id),
  KEY idx_task_slots_heartbeat (heartbeat_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='任务并发槽（多实例 DB 行级许可）';

CREATE TABLE IF NOT EXISTS task_slot_scopes (
  scope_key  VARCHAR(32) NOT NULL COMMENT '串行化作用域：当前仅 global',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (scope_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='并发槽计数串行化锚点';

INSERT IGNORE INTO task_slot_scopes (scope_key) VALUES ('global');