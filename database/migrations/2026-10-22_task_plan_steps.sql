-- ============================================================================
-- 迁移脚本：tasks.plan_steps（计划持久化）
-- ----------------------------------------------------------------------------
-- 适用：**已有数据的库**（不要重跑 schema.sql，那会 DROP 全部表）。
-- 背景：plan 模式生成的计划此前只在 WebSocket plan_review 事件里出现一次，
--       不落库 → 刷新页面后计划消失，任务详情只能看到"执行工具 file_read"
--       这类工具日志，看不到"原本打算做什么"。
-- 内容：tasks 增列 plan_steps，存已确认的计划步骤数组。
-- 注意：MySQL 8 不支持 ADD COLUMN IF NOT EXISTS —— 本脚本**只能执行一次**。
-- 回滚：ALTER TABLE tasks DROP COLUMN plan_steps;
-- 生成：2026-10-22
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

ALTER TABLE tasks
  ADD COLUMN plan_steps JSON DEFAULT NULL
  COMMENT '已确认的计划步骤，如 [{"order":1,"description":"读取 test.txt","tool":"file_read"}]（plan 模式；null 表示无计划）';
