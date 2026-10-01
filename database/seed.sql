-- ============================================================================
-- Verbot 初始化数据脚本（seed.sql）
-- ----------------------------------------------------------------------------
-- 用途   ：填充内置（built-in）技能数据，唯一目标表为 skills
-- 依据   ：doc/电子规划/p0/数据库设计.html（表8：skills — 内置技能定义表）
--          doc/架构决策记录.md「七、命名规范（D5）」
-- 前置   ：必须先执行 database/schema.sql 创建库表
-- 生成日期：2026-09-22（2026-09-28 统一为「工具型」口径：6 条，与数据库设计.html 第 9 节完全一致）
-- ----------------------------------------------------------------------------
-- 【口径说明（2026-09-28 定）】
--   内置 Skill 统一以「工具型」为准，即 Agent 实际可调用的工具能力 6 条：
--     file_search / file_read / web_search / web_scrape / system_monitor / code_exec
--   理由：skills 表服务于 agent_skills 绑定关系，Agent 启动时按绑定关系加载可调工具；
--         若把「前端设计」「编程规范」这类业务规范写进同一张表，会与工具白名单混淆。
--   早期按分工文档编写的 5 条业务型 Skill 定义保留在本文件末尾的注释附录中，
--   如需启用请先单独确认其与权限白名单的关系，再取消注释。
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
--   （id 自增、created_at 由表默认值自动填充，脚本不显式写入）
--   skill_code 统一为全小写 snake_case；name 为中文；parameters 为可执行语义的 JSON。
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 清空内置技能表（可重复执行；会级联清除 agent_skills 中的绑定关系）
DELETE FROM skills;

-- ----------------------------------------------------------------------------
-- 内置技能初始化（共 6 条，全部为 Agent 可调用工具；与 数据库设计.html 第 9 节一致）
--   P0 引入 3 条：file_search / file_read / web_search
--   P1 引入 3 条：web_scrape / system_monitor / code_exec
-- ----------------------------------------------------------------------------
INSERT INTO skills (skill_code, name, description, parameters, phase, is_active) VALUES
(
  'file_search',
  '文件搜索',
  '在指定目录内按名称或通配符检索文件，返回匹配路径与文件元信息（大小、修改时间）。适用场景：定位工程内文件、按类型汇总资料目录、为后续读取确定目标文件。',
  '{"path":"string","pattern":"string","recursive":"boolean"}',
  'P0',
  1
),
(
  'file_read',
  '文件读取',
  '读取本地文件内容并做文本抽取，支持 PDF / Word / Excel / TXT / Markdown。适用场景：分析用户提供的文档、提取表格与正文数据、为总结改写准备素材。',
  '{"path":"string","page":"int"}',
  'P0',
  1
),
(
  'web_search',
  '网页搜索',
  '检索互联网信息并返回标题、摘要与链接列表。适用场景：补充实时事实、查证资料出处、为报告类任务搜集外部素材。',
  '{"query":"string","max_results":"int"}',
  'P0',
  1
),
(
  'web_scrape',
  '网页抓取',
  '抓取指定 URL 的页面内容并解析为结构化文本。适用场景：读取具体网页正文、批量采集页面信息、把网页内容转成可分析的纯文本。',
  '{"url":"string"}',
  'P1',
  1
),
(
  'system_monitor',
  '系统监控',
  '读取本机 CPU / 内存 / 磁盘 / 进程状态。适用场景：任务执行前的资源检查、长时间任务的负载观察、异常发生时的环境排查。',
  '{"metric":"string"}',
  'P1',
  1
),
(
  'code_exec',
  '代码执行',
  '在安全沙箱内动态生成并执行 Python 代码，返回标准输出与异常信息。适用场景：数据清洗与计算、一次性脚本验证、需要程序化处理的中间步骤。',
  '{"code":"string","language":"string"}',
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
-- 校验（执行后应返回 6 行）
-- ============================================================================
-- SELECT id, skill_code, name, phase, is_active FROM skills ORDER BY skill_code;
-- ============================================================================
-- 脚本结束（seed.sql）
-- ============================================================================


-- ============================================================================
-- 【注释附录】早期业务型 Skill 定义（2026-09-28 起默认不启用，仅作留档）
-- ----------------------------------------------------------------------------
-- 来源：doc/分工文档.docx
-- 停用原因：内置 skills 表统一为「工具型」口径；业务规范类条目与 Agent 工具白名单
--           语义不同，混在同一张表会让「可用工具」列表出现不可执行的条目。
-- 如需重新启用：先确认它们是否要参与 agent_skills 绑定与沙箱白名单判定，再取消注释。
-- ============================================================================
-- (
--   'frontend_design', '前端界面设计',
--   '根据需求描述生成或重构前端页面与组件的 HTML/CSS 与交互布局，讲究视觉层级、留白与品牌一致性。适用场景：新建落地页、仪表盘、表单页，或对现有界面做视觉升级与主题美化。',
--   '{"prompt":"string","framework":"string","theme":"string","responsive":"boolean","breakpoints":"array","output_format":"string"}',
--   'P1', 1
-- ),
-- (
--   'frontend_design_review', '前端设计审查',
--   '对既有前端页面做设计走查，检查布局对齐、配色对比度、响应式断点与可访问性，输出带优先级的问题清单与修改建议。适用场景：上线前的 UI 质量把关、设计规范校正与样式回归排查。',
--   '{"target_path":"string","viewport":"string","check_items":"array","min_contrast_ratio":"float","output_format":"string"}',
--   'P1', 1
-- ),
-- (
--   'coding_standard_check', '编程规范检查',
--   '按项目编程规范检查 Agent 产出代码的命名、目录结构、注释、异常处理与依赖使用，输出问题清单、严重级别与修复建议，可选自动修复。适用场景：代码评审、提交前自检与规范基线校验。',
--   '{"target_path":"string","language":"string","rules":"array","severity_threshold":"string","auto_fix":"boolean"}',
--   'P1', 1
-- ),
-- (
--   'code_template_generate', '规范代码生成',
--   '按项目约定的命名与分层规范生成工程或模块骨架，包含目录结构、依赖清单、配置文件、接口示例与单元测试样例。适用场景：新建 Agent 工具模块、微服务子模块与工程初始化。',
--   '{"project_type":"string","language":"string","framework":"string","target_path":"string","with_tests":"boolean"}',
--   'P1', 1
-- ),
-- (
--   'browser_automation', '浏览器自动化',
--   '驱动真实浏览器完成页面导航、元素定位点击、表单填写、滚动与内容抓取，支持多步动作编排、结果截图与页面文本导出。适用场景：需要真实浏览器渲染的网页操作、信息采集与流程自动化。',
--   '{"url":"string","actions":"array","headless":"boolean","timeout_ms":"int","screenshot":"boolean","viewport":"string"}',
--   'P1', 1
-- );
-- ============================================================================