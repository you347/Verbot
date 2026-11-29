-- ============================================================================
-- H3A-J retry 回滚（人工演练用；默认不执行）
-- ============================================================================
-- 对应   ：database/migrations/2026-11-29_job_retry.sql（含 M4 唯一键）
-- 影响   ：删除人工重试来源唯一键、层数约束与两列元数据；
--         先回滚 Java retry 端点及 DTO，再执行本脚本。
-- 顺序   ：必须「先 DROP INDEX，再 DROP COLUMN」（MySQL 删列会隐式删掉列上的索引；
--         显式先删索引可单独验证唯一键已消失，也让回滚顺序与迁移顺序互逆、可读）。
-- 幂等   ：非幂等。MySQL 8.0 没有 DROP INDEX IF EXISTS，重复执行会因对象不存在报错；
--         由迁移登记表保证只执行一次。若删除列时报 "check constraint does not exist"，
--         说明脚本已执行过，按已回滚处理，不要重跑。
-- 顺序约束：drop index → drop check → drop retry_depth → drop retry_of_job_id。
-- ============================================================================

SET NAMES utf8mb4;

ALTER TABLE harness_jobs
  DROP INDEX uk_harness_jobs_retry_of,
  DROP CONSTRAINT chk_harness_jobs_retry_depth,
  DROP COLUMN retry_depth,
  DROP COLUMN retry_of_job_id;
