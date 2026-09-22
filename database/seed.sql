-- ============================================================================
-- Verbot 初始化数据脚本（seed.sql）
-- ----------------------------------------------------------------------------
-- 用途   ：填充 built-in（内置）技能数据，唯一目标表为 skills
-- 依据   ：doc/电子规划/p0/数据库设计.html（表7：skills — 内置技能定义表）
--          doc/架构决策记录.md「七、命名规范（D5）」
-- 前置   ：必须先执行 database/schema.sql 创建库表
-- 生成日期：2026-09-22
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
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 清空内置技能表（可重复执行；会级联清除 agent_skills 中的绑定关系）
DELETE FROM skills;

-- ----------------------------------------------------------------------------
-- 内置技能初始化（共 5 条：前端设计类 2 条、Agent 代码编程规范类 2 条、浏览器使用类 1 条）
-- ----------------------------------------------------------------------------
INSERT INTO skills (skill_code, name, description, parameters, phase, is_active) VALUES
(
  'frontend_design',
  '前端界面设计',
  '根据需求描述生成或重构前端页面与组件的 HTML/CSS 与交互布局，讲究视觉层级、留白与品牌一致性。适用场景：新建落地页、仪表盘、表单页，或对现有界面做视觉升级与主题美化。',
  '{"prompt":"string","framework":"string","theme":"string","responsive":"boolean","breakpoints":"array","output_format":"string"}',
  'P1',
  1
),
(
  'frontend_design_review',
  '前端设计审查',
  '对既有前端页面做设计走查，检查布局对齐、配色对比度、响应式断点与可访问性，输出带优先级的问题清单与修改建议。适用场景：上线前的 UI 质量把关、设计规范校正与样式回归排查。',
  '{"target_path":"string","viewport":"string","check_items":"array","min_contrast_ratio":"float","output_format":"string"}',
  'P1',
  1
),
(
  'coding_standard_check',
  '编程规范检查',
  '按项目编程规范检查 Agent 产出代码的命名、目录结构、注释、异常处理与依赖使用，输出问题清单、严重级别与修复建议，可选自动修复。适用场景：代码评审、提交前自检与规范基线校验。',
  '{"target_path":"string","language":"string","rules":"array","severity_threshold":"string","auto_fix":"boolean"}',
  'P1',
  1
),
(
  'code_template_generate',
  '规范代码生成',
  '按项目约定的命名与分层规范生成工程或模块骨架，包含目录结构、依赖清单、配置文件、接口示例与单元测试样例。适用场景：新建 Agent 工具模块、微服务子模块与工程初始化。',
  '{"project_type":"string","language":"string","framework":"string","target_path":"string","with_tests":"boolean"}',
  'P1',
  1
),
(
  'browser_automation',
  '浏览器自动化',
  '驱动真实浏览器完成页面导航、元素定位点击、表单填写、滚动与内容抓取，支持多步动作编排、结果截图与页面文本导出。适用场景：需要真实浏览器渲染的网页操作、信息采集与流程自动化。',
  '{"url":"string","actions":"array","headless":"boolean","timeout_ms":"int","screenshot":"boolean","viewport":"string"}',
  'P1',
  1
)
ON DUPLICATE KEY UPDATE
  name        = VALUES(name),
  description = VALUES(description),
  parameters  = VALUES(parameters),
  phase       = VALUES(phase),
  is_active   = VALUES(is_active);

-- ============================================================================
-- 校验（执行后应返回 5 行）
-- ============================================================================
-- SELECT id, skill_code, name, phase, is_active FROM skills ORDER BY skill_code;
-- ============================================================================
-- 脚本结束（seed.sql）
-- ============================================================================