-- ============================================================================
-- CLC-R1 W0-B · 任务交接契约表（additive）
-- ============================================================================
-- 日期   ：2026-12-02
-- 依据   ：doc/电子规划/ag/design/CLC-R1-升级修复/03-上下文配方与交接契约.md §4.3
--          doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md §4.1
-- 范围（只增不改）：
--   1) 新建 task_handoffs：任务交接契约，字段与 03 §4.3 完全一致；
--      只追加，不提供 UPDATE/DELETE 契约；
--   2) payload_json 有界（≤16KB），只放引用/摘要/短枚举，
--      不放工具正文、完整对话、token/密钥/Authorization 或原始 trace。
-- 边界：
--   - 不建物理外键（与 task_run_recoveries/tool_result_events 同风格，
--     任务/用户归属由 Java 按 tasks.id + tasks.user_id 逻辑校验）；
--   - 不改 tasks / task_steps / task_run_recoveries 等既有表结构与数据；
--   - 写权归属：Java（callback 包，X-Internal-Key 通道）。
-- 幂等（重复执行保护）：
--   - CREATE TABLE IF NOT EXISTS —— 重复执行不报错、不产生半套结构；
--     若表已存在但结构不符，本脚本不会修正，需人工比对（fail-closed）；
--   - db_migrate 执行器以 schema_migrations 登记已应用文件（1050 在
--     DEFAULT_TOLERATED_CODES 内按已应用对齐），正常路径不会重复执行。
-- 回滚   ：见同目录 2026-12-02_task_handoffs_rollback.sql（只删本卡新增对象）。
-- 执行纪律：
--   - 文件内不含 USE；目标库由命令行/环境指定；
--   - 本卡只在隔离 MySQL 演练，不触碰生产/共享库。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) task_handoffs：任务交接契约（字段逐项对齐 03 §4.3）
-- ----------------------------------------------------------------------------
--   唯一键 (task_id, run_id, handoff_hash)：同一任务同一 run 的同一份规范化
--   契约重复提交幂等；run_id 缺省用空串而不是 NULL（MySQL 唯一索引对 NULL
--   不判重，留 NULL 会让结构性判重整条失效）。
--   索引 (task_id, id)：支撑「该任务最新一条」按 id 倒序读取。
CREATE TABLE IF NOT EXISTS task_handoffs (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id          BIGINT UNSIGNED NOT NULL,
  run_id           CHAR(36) NOT NULL DEFAULT '',
  session_id       VARCHAR(64) NOT NULL DEFAULT '',
  user_id          BIGINT UNSIGNED NOT NULL,
  contract_version INT NOT NULL,
  handoff_hash     CHAR(64) NOT NULL,
  payload_json     JSON NOT NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task_handoffs_hash (task_id, run_id, handoff_hash),
  KEY idx_task_handoffs_latest (task_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='任务交接契约（只追加；payload 有界，不放原始 trace）';

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 表结构：
-- SHOW CREATE TABLE task_handoffs\G
-- 2) 唯一键与最新索引：
-- SELECT index_name, non_unique,
--        GROUP_CONCAT(column_name ORDER BY seq_in_index) AS cols
--   FROM information_schema.statistics
--  WHERE table_schema = DATABASE() AND table_name = 'task_handoffs'
--  GROUP BY index_name, non_unique;
-- 3) 重复执行复核：整段脚本再执行一次，应为无操作（表已存在）。
