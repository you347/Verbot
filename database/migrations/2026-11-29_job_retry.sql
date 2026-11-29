-- ============================================================================
-- H3A-J retry：harness_jobs 人工重试链元数据 + 来源唯一约束（M4）
-- ============================================================================
-- 日期   ：2026-11-29
-- 对应   ：contracts/openapi/java-api.yaml（JobPublic/InternalJob/InternalJobClaimData）
-- 范围   ：1) 新增 retry_of_job_id/retry_depth 两列与 retry_depth 0..3 约束；
--          2) 新增 uk_harness_jobs_retry_of（retry_of_job_id 唯一，M4）。
--         既有行自动 retry_of_job_id=NULL、retry_depth=0，不改状态/参数/事件。
-- 唯一索引语义（务必读）：
--   MySQL 的唯一索引允许**多个 NULL**（与「NULL 互不相等」一致），因此
--     - 原始 Job（retry_of_job_id IS NULL）可以有任意多条，不受本约束影响；
--     - 只有**非 NULL** 的 retry_of_job_id 被唯一化：同一个原 Job 最多产生一条直接 retry。
--   这不是「全表唯一」，也不阻止一条 retry 再被重试（链式 depth 1..3 的每层来源各不相同）。
-- 执行   ：由 schema_migrations 管理，MySQL 8.0；本脚本不含 USE，不隐式改库。
-- 幂等   ：非幂等（ALTER ... ADD COLUMN/ADD UNIQUE KEY 重复执行会报错）；
--         由迁移登记表保证只执行一次，重复应用前先确认对象不存在。
-- 回滚   ：database/migrations/2026-11-29_job_retry_rollback.sql
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE harness_jobs
  ADD COLUMN retry_of_job_id VARCHAR(36) DEFAULT NULL
    COMMENT '人工重试来源 Job ID（NULL=原始 Job）' AFTER run_id,
  ADD COLUMN retry_depth INT NOT NULL DEFAULT 0
    COMMENT '人工重试层数（0..3）' AFTER retry_of_job_id,
  ADD CONSTRAINT chk_harness_jobs_retry_depth CHECK (retry_depth BETWEEN 0 AND 3),
  ADD UNIQUE KEY uk_harness_jobs_retry_of (retry_of_job_id);

-- 校验（人工）：应看到 uk_harness_jobs_retry_of 的 non_unique=0，且 retry_of_job_id 允许多个 NULL。
--   SELECT index_name, non_unique, column_name
--     FROM information_schema.statistics
--    WHERE table_schema = DATABASE() AND table_name = 'harness_jobs'
--      AND index_name = 'uk_harness_jobs_retry_of';
