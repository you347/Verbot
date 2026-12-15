SET NAMES utf8mb4;

-- 2026-12-06: Tool / Skill 语义拆分
--   tools/agent_tools      = 原子可执行能力（原 skills/agent_skills）
--   skills/agent_skills    = 工作流/方法论（新表）
-- 迁移后：所有现有 Agent 自动绑定全部启用工具；工作流技能不默认绑定，可在 Agent 编辑页按需选择。
--
-- 回滚见 2026-12-06_tools_skills_split_rollback.sql（会丢失迁移后新建的工作流技能绑定）。

-- fresh-schema 兼容（2026-12-15）：新库 schema.sql 已是拆分后的结构
-- （tools/agent_tools 已存在、skills/agent_skills 是工作流表）；
-- 仅在旧结构（skills 含 parameters 列）时执行 RENAME/ALTER 结构迁移，
-- 新库跳过结构迁移、仅保留幂等的数据回填（risk_level/工作流技能/全量工具绑定）。
SET @pre_split_tools := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'skills'
    AND COLUMN_NAME = 'parameters'
);
SET @legacy_split_rename := IF(@pre_split_tools > 0,
  'RENAME TABLE skills TO tools, agent_skills TO agent_tools',
  'SELECT 1'
);
PREPARE stmt FROM @legacy_split_rename;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @legacy_split_tools_alter := IF(@pre_split_tools > 0,
  'ALTER TABLE tools
  CHANGE COLUMN skill_code tool_code VARCHAR(30) NOT NULL COLLATE utf8mb4_bin
    COMMENT ''工具代码（全小写 snake_case）'',
  ADD COLUMN risk_level VARCHAR(10) NOT NULL DEFAULT ''medium''
    COMMENT ''风险等级：low/medium/high'' AFTER parameters,
  RENAME INDEX uk_skills_skill_code TO uk_tools_tool_code',
  'SELECT 1'
);
PREPARE stmt FROM @legacy_split_tools_alter;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @legacy_split_agents_alter := IF(@pre_split_tools > 0,
  'ALTER TABLE agent_tools
  CHANGE COLUMN skill_id tool_id BIGINT UNSIGNED NOT NULL COMMENT ''工具ID，外键→tools.id'',
  RENAME INDEX uk_agent_skills_agent_id_skill_id TO uk_agent_tools_agent_id_tool_id',
  'SELECT 1'
);
PREPARE stmt FROM @legacy_split_agents_alter;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

CREATE TABLE IF NOT EXISTS skills (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  skill_code     VARCHAR(40)     NOT NULL COLLATE utf8mb4_bin,
  name           VARCHAR(80)     NOT NULL,
  description    VARCHAR(500)    NOT NULL,
  trigger_text   VARCHAR(500)    DEFAULT NULL,
  workflow       TEXT            DEFAULT NULL,
  constraints    TEXT            DEFAULT NULL,
  required_tools JSON            DEFAULT NULL,
  phase          VARCHAR(10)     NOT NULL DEFAULT 'P1',
  is_active      TINYINT         NOT NULL DEFAULT 1,
  created_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_skills_skill_code (skill_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工作流技能定义表';

CREATE TABLE IF NOT EXISTS agent_skills (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  agent_id   BIGINT UNSIGNED NOT NULL,
  skill_id   BIGINT UNSIGNED NOT NULL,
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_skills_agent_id_skill_id (agent_id, skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent工作流技能关联表';

UPDATE tools SET risk_level = 'low' WHERE tool_code IN (
  'file_search','file_read','system_monitor','web_search','web_scrape','office_read',
  'kwey_search','kwey_read','daymind_query_schedule','daymind_due_reminders'
);
UPDATE tools SET risk_level = 'high' WHERE tool_code IN (
  'file_write','code_exec','shell_exec','kwey_write','kwey_create'
);
UPDATE tools SET risk_level = 'medium' WHERE tool_code IN (
  'kwey_append','office_docx_write','office_xlsx_write','daymind_create_task',
  'daymind_update_task','daymind_delete_task','daymind_create_habit','daymind_check_habit'
);

INSERT INTO skills (skill_code, name, description, trigger_text, workflow, constraints, required_tools, phase, is_active) VALUES
('frontend_design','前端设计','生成有辨识度的生产级前端界面：排版、色彩、布局、动效与可运行代码。','用户要求做页面、组件、落地页、仪表盘，或要求修复“AI 味/模板感”界面时。','1. 先确认目标用户、场景、现有设计系统与不可改约束；\n2. 给出视觉方向与信息架构，再动手；\n3. 用真实可运行代码实现（HTML/CSS/JS 或项目已有框架）；\n4. 检查响应式、可访问性、焦点态与动效降级；\n5. 交付前在真实渲染环境复核。','禁止只给设计描述不给代码；禁止引入项目未使用的第二套设计系统；不得牺牲可读性与可访问性换取视觉效果；必须复用项目已有设计令牌。','["file_search","file_read","file_write","code_exec","shell_exec"]','P1',1),
('desktop_agent_ui','桌面 Agent UI','设计/实现/审查桌面 Agent 外壳、会话流、输入框、工具反馈与工作区布局。','用户要做或修桌面 Agent 工作台、会话状态、工具执行反馈、多窗口与输入法体验时。','1. 先识别现有组件系统与窗口约束；\n2. 明确任务生命周期与三态（执行中/暂停/失败）；\n3. 设计渐进披露：结论常显、证据可展开、原始输出折叠；\n4. 处理滚动、阴影裁切、IME 与焦点；\n5. 用真实窗口/真实交互验收。','不得引入第二套组件库；失败与阻断必须外露；输入框不得因流式更新丢焦点；动效必须支持 reduced-motion。','["file_search","file_read","file_write","code_exec"]','P1',1),
('product_manager','产品经理工作流','PRD、用户故事、竞品分析、路线图、SaaS 指标与产品决策评审。','用户要求写/评审 PRD、拆用户故事、做竞品分析、优先级、路线图或产品指标诊断时。','1. 先明确决策目标与受众；\n2. 区分事实、假设与未知；\n3. 用模板组织问题/机会/方案/指标；\n4. 给出取舍与反模式；\n5. 输出可执行下一步。','所有结论必须标注假设；不得编造数据；必须显式写出权衡；优先给出决策而非堆模板。','["file_read","file_write","office_docx_write","web_search","web_scrape"]','P1',1),
('resume_copilot','简历打磨与定制','从结构化经历源出发，按 JD 生成不矛盾、可复用的定制简历。','用户要创建/优化/定制简历、按 JD 调整、去 AI 味或做 ATS 关键词对齐时。','1. 先建立唯一事实来源（经历源）；\n2. 解析 JD 与规则；\n3. 从经历源取材生成专用版本；\n4. 逐句纠偏、去 AI 味、检查版式与 ATS；\n5. 交付前人工确认。','禁止编造经历；所有版本必须来自同一经历源；不得跨版本新增事实；敏感背景按用户配置脱敏。','["file_read","file_write","office_docx_write"]','P1',1)
ON DUPLICATE KEY UPDATE name=VALUES(name), description=VALUES(description), trigger_text=VALUES(trigger_text), workflow=VALUES(workflow), constraints=VALUES(constraints), required_tools=VALUES(required_tools), is_active=VALUES(is_active);

-- 现有 Agent 全部补齐启用工具（用户选择的“迁移为全部启用工具”）
INSERT IGNORE INTO agent_tools (agent_id, tool_id)
SELECT a.id, t.id FROM agent_configs a CROSS JOIN tools t
WHERE a.is_deleted = 0 AND t.is_active = 1;

-- 工作流技能不默认绑定：它是可选的编排方法论，由 Agent 编辑页按需选择。