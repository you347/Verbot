-- ============================================================================
-- H3-01 · 任务运行恢复记录与状态机（task_run_recoveries）
-- ============================================================================
-- 日期   ：2026-12-01
-- 依据   ：doc/后续任务安排-2026-11-29.md §7（H3-01 验收）；
--          doc/audit_2026-11-27/10-remediation-upgrade-plan.md §11.3（Phase 3 安全恢复）；
--          doc/电子规划/ag/design/Agent-Harness-执行面设计.md §8.2/§11.4
-- 范围（additive，只增不改）：
--   1) 新建 task_run_recoveries 一张表，作为「一次恢复尝试」的持久化真源：
--      来源 run / 目标 run / 原因 / 状态机 / 幂等键 / 持有者租约 / 尝试次数 / 最近错误；
--   2) 唯一性三组：recovery_id、dedup_key、(source_run_id, target_run_id)；
--   3) 索引：target_run_id、task_id+created_at、status+lease_until、user_id+created_at；
--   4) 不建物理外键（与 harness_jobs/task_runs/task_events 现有风格一致：归属只做逻辑校验）。
-- 状态机（本卡只落记录与迁移，不做恢复执行）：
--   pending → claimed → dispatching → running → succeeded
--   旁路：pending/claimed/dispatching/running → failed | cancelled
--   终态 = succeeded / failed / cancelled；终态不可回退（任何终态 → 其它状态一律拒绝）；
--   claim 只接受 pending（CAS：UPDATE ... WHERE status='pending'，单赢家）；
--   非终态迁移必须同时满足：claimed_by = 当前持有者、lease_until > now（过期/非 owner 拒绝）。
-- 唯一性口径（务必读）：
--   - dedup_key 全局唯一：sha256("task_run_recovery|" + task_id + "|" + source_run_id + "|" + reason)，
--     同一恢复意图重复提交（即使调用方重新生成了 target_run_id）命中同一行并返回既有记录，
--     不重复插入、不改写既有行的 target_run_id（首次提议者胜出）。
--   - (source_run_id, target_run_id) 唯一：同一「源 run → 目标 run」最多一条恢复记录，
--     保证审计口径下同一对 run 不会被记录多次；同一 source 若出现不同 target（不同恢复
--     意图），由 dedup_key（含 reason）区分，是否允许由 H3-02 的恢复资格判定约束。
--   - 只有非空的 source/target 才受该唯一键约束（两列均 NOT NULL，故等价于全表口径）。
-- 字段语义要点：
--   - recovery_id  VARCHAR(36)：Java 生成 UUID，对外唯一标识；
--   - task_id/user_id：user_id 为 tasks.user_id 快照，查询隔离维度（不信任调用方自由填写）；
--   - source_run_id/target_run_id：task_runs.run_id（UUID，CHAR(36) 口径）；target 不得等于 source；
--   - status：见上状态机；CHECK 约束限死合法枚举，避免 Python/脚本写入脏状态；
--   - claimed_by/lease_until：claim 写入/续租；进入终态时清空 lease_until（claimed_by 保留审计）；
--   - attempts：成功 claim 次数（每次 claim +1；不因迁移增加）；
--   - last_error：≤512 字符错误摘要，禁止正文/密钥/宿主路径。
-- 明确不做（H3-01 边界）：
--   - 不做恢复执行、不创建 task_runs、不写 canonical event（run_recovered 留给 H3-02/主控）；
--   - 不改 EventRegistry / contracts / orchestrator / Python / 前端；
--   - 不建外键、不回填历史、不新增定时清扫（过期租约的清扫策略留给后续卡）。
-- 幂等：
--   - CREATE TABLE IF NOT EXISTS + 索引内联：重复执行不报错、不产生半套结构；
--   - 新表 additive，不触碰既有行。
-- 执行纪律：
--   - 应用到 3307 的 verbot 与 verbot_test（同一脚本、库名由命令行指定，文件内不含 USE）；
--   - 回滚：见同目录 2026-12-01_task_run_recoveries_rollback.sql（仅删本表，人工演练）。
-- ============================================================================

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS task_run_recoveries (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '自增主键',
  recovery_id   VARCHAR(36)  NOT NULL COMMENT '恢复记录ID（Java 生成 UUID，跨进程唯一）',
  task_id       BIGINT UNSIGNED NOT NULL COMMENT '归属任务ID（tasks.id；逻辑关联，无物理外键）',
  user_id       BIGINT UNSIGNED NOT NULL COMMENT '归属用户ID（tasks.user_id 快照；查询隔离维度）',
  source_run_id VARCHAR(36)  NOT NULL COMMENT '被恢复的源运行ID（task_runs.run_id；UUID）',
  target_run_id VARCHAR(36)  NOT NULL COMMENT '恢复目标运行ID（task_runs.run_id；UUID，不得等于 source）',
  reason        VARCHAR(64)  NOT NULL COMMENT '恢复原因（waiting_input/clean_boundary/...；短枚举，小写归一）',
  status        VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/claimed/dispatching/running/succeeded/failed/cancelled',
  dedup_key     CHAR(64)     NOT NULL COMMENT '幂等键：sha256(task_id|source_run_id|reason)；不含 target_run_id',
  claimed_by    VARCHAR(64)  DEFAULT NULL COMMENT '当前恢复执行者ID（claim 写入；非 owner 不得迁移）',
  lease_until   DATETIME(3)  DEFAULT NULL COMMENT '租约到期（claim/非终态迁移续租；过期后迁移失败）',
  attempts      INT          NOT NULL DEFAULT 0 COMMENT '成功 claim 次数（每次 claim +1）',
  last_error    VARCHAR(512) DEFAULT NULL COMMENT '最近错误摘要（≤512 字符；禁止正文/密钥/宿主路径）',
  created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '创建时间',
  updated_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) COMMENT '最近状态变更时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_run_recoveries_recovery_id (recovery_id),
  UNIQUE KEY uk_task_run_recoveries_dedup_key (dedup_key),
  -- 同一「源 run → 目标 run」最多一条恢复记录（审计口径；详见文件头「唯一性口径」）。
  UNIQUE KEY uk_task_run_recoveries_source_target (source_run_id, target_run_id),
  KEY idx_task_run_recoveries_target (target_run_id),
  KEY idx_task_run_recoveries_task_created (task_id, created_at),
  KEY idx_task_run_recoveries_status_lease (status, lease_until),
  KEY idx_task_run_recoveries_user_created (user_id, created_at),
  CONSTRAINT chk_task_run_recoveries_status
    CHECK (status IN ('pending','claimed','dispatching','running','succeeded','failed','cancelled')),
  CONSTRAINT chk_task_run_recoveries_distinct_runs
    CHECK (source_run_id <> target_run_id),
  CONSTRAINT chk_task_run_recoveries_attempts CHECK (attempts >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='任务运行恢复记录（H3-01；dedupe + 单赢家 claim + owner/租约守卫的状态机）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表与索引：
-- SHOW CREATE TABLE task_run_recoveries\G
-- 2) 唯一键齐备（应含 PRIMARY + uk_task_run_recoveries_recovery_id/dedup_key/source_target）：
-- SELECT index_name, non_unique, GROUP_CONCAT(column_name ORDER BY seq_in_index)
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'task_run_recoveries'
--  GROUP BY index_name, non_unique;
-- 3) CHECK 约束（MySQL 8.0.16+ 生效）：
-- SELECT constraint_name, check_clause FROM information_schema.check_constraints
--  WHERE constraint_schema = DATABASE()
--    AND constraint_name LIKE 'chk_task_run_recoveries%';
-- 4) 幂等复核：整段脚本再执行一次不报错，表结构不变。