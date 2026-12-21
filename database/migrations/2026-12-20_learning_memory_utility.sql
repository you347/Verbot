-- ============================================================================
-- LA-1 / LA-02 · 学习与适应：记忆效用列 + memory_feedback 审计账本
-- ============================================================================
-- 日期   ：2026-12-20
-- 依据   ：docs/06-learning-adaptation-design.md §6.1 / §19.5 LA-02
-- 范围（只增不改，additive）：
--   1) agent_memories / global_memories 各新增效用与验证计数 5 列：
--        utility_score   DECIMAL(4,3) NOT NULL DEFAULT 0.500  （[0,1]，0.5=中性）
--        use_count       INT UNSIGNED NOT NULL DEFAULT 0
--        last_used_at    DATETIME DEFAULT NULL
--        confirm_count   INT UNSIGNED NOT NULL DEFAULT 0
--        contradict_count INT UNSIGNED NOT NULL DEFAULT 0
--   2) 新表 memory_feedback：记忆反馈审计账本（只追加，Java 唯一写者）；
--      唯一键 (task_id, memory_type, memory_id, signal) 保证同任务同记忆同信号只结算一次。
-- 历史数据：
--   - 旧行 utility_score 由 DEFAULT 0.500 回填；不迁移历史数据、不伪造计数。
-- 明确不做：
--   - 不改既有列类型/可空性/默认值，不重命名列；
--   - 不写业务数据；不建物理外键（与 M1/P5 增量表同风格）。
-- 执行纪律：
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS；本脚本只能执行一次
--     （重复执行报 1060/1050，属预期保护）；
--   - 回滚：见同目录 2026-12-20_learning_memory_utility_rollback.sql。
-- ============================================================================

ALTER TABLE agent_memories
  ADD COLUMN utility_score DECIMAL(4,3) NOT NULL DEFAULT 0.500
    COMMENT '记忆效用分 [0,1]，0.5=中性（LA-1）' AFTER acl,
  ADD COLUMN use_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '被召回进入上下文的次数（LA-1）' AFTER utility_score,
  ADD COLUMN last_used_at DATETIME DEFAULT NULL
    COMMENT '最近一次被使用时间（LA-1）' AFTER use_count,
  ADD COLUMN confirm_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务正向确认次数（LA-1）' AFTER last_used_at,
  ADD COLUMN contradict_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务反向/纠正次数（LA-1）' AFTER confirm_count;

ALTER TABLE global_memories
  ADD COLUMN utility_score DECIMAL(4,3) NOT NULL DEFAULT 0.500
    COMMENT '记忆效用分 [0,1]，0.5=中性（LA-1）' AFTER acl,
  ADD COLUMN use_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '被召回进入上下文的次数（LA-1）' AFTER utility_score,
  ADD COLUMN last_used_at DATETIME DEFAULT NULL
    COMMENT '最近一次被使用时间（LA-1）' AFTER use_count,
  ADD COLUMN confirm_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务正向确认次数（LA-1）' AFTER last_used_at,
  ADD COLUMN contradict_count INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '独立任务反向/纠正次数（LA-1）' AFTER confirm_count;

CREATE TABLE IF NOT EXISTS memory_feedback (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id        BIGINT UNSIGNED NOT NULL,
  task_id        BIGINT UNSIGNED NOT NULL,
  run_id         CHAR(36)     DEFAULT NULL,
  agent_id       BIGINT UNSIGNED DEFAULT NULL,
  memory_type    VARCHAR(20)  NOT NULL COMMENT 'agent_memory/global_memory',
  memory_id      BIGINT UNSIGNED NOT NULL,
  `signal`       VARCHAR(32)  NOT NULL COMMENT '见 docs/06-learning-adaptation-design.md §5.1 枚举（保留字需反引号）',
  delta          DECIMAL(4,3) NOT NULL COMMENT '本模块计算并应用后的 delta（审计用）',
  utility_after  DECIMAL(4,3) DEFAULT NULL COMMENT '应用后效用分快照',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_feedback_once (task_id, memory_type, memory_id, `signal`),
  KEY idx_memory_feedback_memory (memory_type, memory_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='记忆反馈审计账本（只追加）';
