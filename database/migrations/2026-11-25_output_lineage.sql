-- ============================================================================
-- D1-2 · 产物 lineage（outputs ↔ task/run/step/tool）
-- ============================================================================
-- 日期   ：2026-11-25
-- 依据   ：doc/电子规划/ag/cards/D1-2-OUTPUT-LINEAGE.md §3
-- 范围（只增不改）：
--   1) outputs 追加 3 列，记录产物来源：
--        run_id      CHAR(36)    NULL  来源运行（task_runs.run_id；必须属于该 task_id）
--        step_order  INT         NULL  产生该产物的步骤序号（与 task_steps.step_order 同口径）
--        source_tool VARCHAR(64) NULL  产生该产物的工具（file_write / office_docx_write / office_xlsx_write）
--   2) 不改既有列类型/可空性/索引，不改既有行（历史行三列为 NULL = 未知来源，不伪造）；
--   3) 新列全部可空，旧 writer（不写这三列）继续工作；不建外键（与其他表同口径）。
-- 明确不做：
--   - 不改 outputs 下载/快照/云同步逻辑；
--   - 不伪造 template_id（当前无 task→template 关联，模板 lineage 另卡）；
--   - 不回填历史行来源（无法从日志还原）。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控在备份后统一执行一次；
--   - MySQL 8 不支持 ADD COLUMN IF NOT EXISTS，重复执行会报 1060（预期保护，
--     不会产生半套结构）；
--   - 应用前建议记录基线：SELECT COUNT(*) FROM outputs;
-- 回滚：见同目录 2026-11-25_output_lineage_rollback.sql。
-- ============================================================================

-- 3 列都追加到表尾（MySQL 8 可 INSTANT；不用 AFTER 引用同语句新增列，避免依赖顺序）
ALTER TABLE outputs
  ADD COLUMN run_id      CHAR(36)    DEFAULT NULL COMMENT '来源运行 ID（task_runs.run_id，须属于该 task_id）；NULL=未知来源',
  ADD COLUMN step_order  INT         DEFAULT NULL COMMENT '产生该产物的步骤序号（与 task_steps.step_order 同口径）；NULL=未知',
  ADD COLUMN source_tool VARCHAR(64) DEFAULT NULL COMMENT '产生该产物的工具（file_write/office_docx_write/office_xlsx_write）；NULL=未知';