-- ============================================================================
-- Verbot 初始化数据脚本（seed.sql）
-- ----------------------------------------------------------------------------
-- 用途   ：填充 built-in（内置）技能数据，唯一目标表为 skills
-- 依据   ：doc/电子规划/p0/数据库设计.html 第 9 节（6 条工具型内置技能）
--          doc/架构决策记录.md「七、命名规范（D5）」「十一、沙箱策略」
-- 前置   ：必须先执行 database/schema.sql 创建库表
-- 生成日期：2026-09-22（2026-10-05 改为以 6 条工具型 Skill 为准）
-- ----------------------------------------------------------------------------
-- 【可重复执行说明】
--   本脚本先执行 DELETE FROM skills 再插入，可反复执行而不会产生主键冲突；
--   同时附带 INSERT ... ON DUPLICATE KEY UPDATE，以 uk_skills_skill_code 为幂等键，
--   即使跳过 DELETE 也能保证重复执行时数据收敛到同一状态。
--
-- 【注意】DELETE FROM skills 会经由外键 fk_agent_skills_skill_id（ON DELETE CASCADE）
--         级联删除 agent_skills 中已绑定的技能关联记录，请仅在初始化环境执行。
--
-- 【字段对齐】仅使用 schema.sql 中 skills 表已存在的字段：
--   skill_code / name / description / parameters / phase / is_active
--   （id 自增、created_at / updated_at 由表默认值自动填充，脚本不显式写入）
--   skill_code 统一为全小写 snake_case；name 为中文；parameters 为可执行语义的 JSON。
--
-- 【关于 phase / is_active 与实际可调用性的关系】
--   is_active=1 表示「已登记到 skills 表」，不代表「立即可被 Agent 调用」。
--   实际可调用性由 ai-python/app/safety/sandbox_guard.py 控制（架构决策记录 §11）：
--     - file_search / file_read / web_search / web_scrape / system_monitor
--       属只读低危工具，P0 即开放；
--     - code_exec 在 P0/P1 由 sandbox_guard 直接拒绝并提示「P2 阶段开放」，
--       登记在表但实际调用会被拦截，待 P2 Docker 沙箱就位后放开。
--     - shell_exec 暂未登记为 Skill（架构决策记录 §11 同样标 P2 开放，
--       后续若纳入可在此追加一行，phase='P2'）。
--
-- 【与 HTML 第 9 节的差异】
--   6 条工具型 Skill 的 skill_code / name / description / parameters / is_active
--   严格按数据库设计.html 第 9 节原文；仅将 code_exec 的 phase 由 HTML 原文的 'P1'
--   调整为 'P2'，以与架构决策记录第十一节沙箱策略（P2 起开放 code_exec）一致——
--   ADR 是真源，与旧文档冲突时以 ADR 为准。
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 清空内置技能表（可重复执行；会级联清除 agent_skills 中的绑定关系）
DELETE FROM skills;

-- ----------------------------------------------------------------------------
-- 内置技能初始化（共 6 条工具型 Skill，依据数据库设计.html 第 9 节）
-- ----------------------------------------------------------------------------
INSERT INTO skills (skill_code, name, description, parameters, phase, is_active) VALUES
(
  'file_search',
  '文件搜索',
  '搜索指定路径下的文件',
  '{"path":"string","pattern":"string","recursive":"boolean"}',
  'P0',
  1
),
(
  'file_read',
  '文件读取',
  '读取文件内容(PDF/Word/Excel/TXT)',
  '{"path":"string","page":"int"}',
  'P0',
  1
),
(
  'web_search',
  '网页搜索',
  '搜索互联网信息',
  '{"query":"string","max_results":"int"}',
  'P0',
  1
),
(
  'web_scrape',
  '网页抓取',
  '抓取网页内容并解析',
  '{"url":"string"}',
  'P1',
  1
),
(
  'system_monitor',
  '系统监控',
  '获取CPU/内存/进程状态',
  '{"metric":"string"}',
  'P1',
  1
),
(
  'code_exec',
  '代码执行',
  '动态生成并执行Python代码(沙箱隔离)',
  '{"code":"string","language":"string"}',
  'P2',
  1
)
ON DUPLICATE KEY UPDATE
  name        = VALUES(name),
  description = VALUES(description),
  parameters  = VALUES(parameters),
  phase       = VALUES(phase),
  is_active   = VALUES(is_active);

-- ============================================================================
-- 校验（执行后应返回 6 行）
-- ============================================================================
-- SELECT id, skill_code, name, phase, is_active FROM skills ORDER BY skill_code;
-- ============================================================================
-- 脚本结束（seed.sql）
-- ============================================================================
