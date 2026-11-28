-- ============================================================================
-- R-07 · Harness Phase 0 迁移前/后只读诊断（不自动执行、不改数据）
-- ============================================================================
-- 日期   ：2026-11-27
-- 用途：迁移前确认 task_steps 历史重复与索引现状，迁移后核对结构是否齐全。
-- 纪律：全部只读；发现重复数据时由主控人工决定保留/合并，**不要静默删除生产行**。
-- ============================================================================

-- 0) 基线行数（写进变更记录，回滚/核对用）
SELECT COUNT(*) AS task_steps_rows FROM task_steps;
SELECT COUNT(*) AS tasks_rows FROM tasks;
SELECT COUNT(*) AS llm_usage_rows FROM llm_usage;
SELECT COUNT(*) AS outputs_rows FROM outputs;

-- 1) task_steps 索引现状（迁移前应只有 idx_task_steps_task_id_step_order；
--    迁移后应为 uk_task_steps_run_order 且不再有旧索引）
SHOW INDEX FROM task_steps;

-- 2) 历史重复诊断（按新唯一键口径 (task_id, run_id, step_order) 分组）：
--    迁移后历史行 run_id 全为 NULL，MySQL 唯一索引对 NULL 不判重，因此不会被卡住；
--    本查询用于确认未来非空 run 写入前的潜在冲突面（当前应只有 run_id IS NULL 分组）。
SELECT task_id, run_id, step_order, COUNT(*) AS cnt, MIN(id) AS min_id, MAX(id) AS max_id
FROM task_steps
GROUP BY task_id, run_id, step_order
HAVING COUNT(*) > 1
ORDER BY cnt DESC
LIMIT 100;

-- 2.1) 若历史上同一 (task_id, step_order) 有多行（run_id 将全部为 NULL），
--      仅告警、不删；迁移后新 run 写入不受影响。
SELECT task_id, step_order, COUNT(*) AS cnt
FROM task_steps
GROUP BY task_id, step_order
HAVING COUNT(*) > 1
ORDER BY cnt DESC
LIMIT 100;

-- 3) outputs 的 task_id 索引现状（R-07 结论：外键 fk_outputs_task_id 会自动创建
--    首列 task_id 的索引，足以支撑 Output API 过滤；若输出里没有该索引/首列不是 task_id
--    再考虑补索引，不要盲目新增）
SELECT index_name, seq_in_index, column_name
FROM information_schema.statistics
WHERE table_schema = DATABASE() AND table_name = 'outputs'
ORDER BY index_name, seq_in_index;

-- 4) tasks stop 三列 / llm_usage 新列 / task_steps.run_id 是否存在（迁移后核对）
SELECT table_name, column_name, column_type, is_nullable
FROM information_schema.columns
WHERE table_schema = DATABASE()
  AND ((table_name = 'task_steps' AND column_name = 'run_id')
    OR (table_name = 'tasks' AND column_name IN ('stop_requested_at', 'stop_confirmed_at', 'stop_error'))
    OR (table_name = 'llm_usage' AND column_name IN
        ('run_id', 'cached_input_tokens', 'cache_creation_input_tokens', 'cache_report_status', 'tool_cache_hits')))
ORDER BY table_name, ordinal_position;

-- 5) 迁移后停止语义核对（不写库）：请求/确认/失败三态分布
SELECT
  SUM(stop_requested_at IS NOT NULL) AS requested_rows,
  SUM(stop_confirmed_at IS NOT NULL) AS confirmed_rows,
  SUM(stop_error IS NOT NULL)        AS failed_rows
FROM tasks;