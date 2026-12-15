-- ============================================================================
-- Verbot 初始化数据脚本（seed.sql）
-- ----------------------------------------------------------------------------
-- 用途   ：填充内置（built-in）技能数据，以及 P1 演示用的演示用户 / 演示 API Key / 演示 Agent 种子数据
-- 依据   ：doc/电子规划/p1/P1落地设计.md §4.8（工具清单一致性冻结表）
--          doc/架构决策记录.md v1.7（纠正项 C2 演示 Agent、D15 沙箱阶段、D5 命名规范）
--          doc/电子规划/p0/数据库设计.html（表8：skills — 内置技能定义表）
-- 前置   ：必须先执行 database/schema.sql 创建库表
-- 生成日期：2026-09-22（2026-10-05 G0-2 按 §4.8 冻结为 8 条并补演示数据）
-- ----------------------------------------------------------------------------
-- 【口径说明（2026-10-24 起：exec 工具通电；2026-11-28 R-13 补齐 Office/DayMind）】
--   内置 Skill 统一以「工具型」为准，共 30 条，全部 is_active=1：
--     P1 可用：file_search / file_read / file_write / system_monitor / web_search / web_scrape
--     P1 可用：kwey_search / kwey_read / kwey_write / kwey_append / kwey_create
--     P1 可用：office_docx_write / office_xlsx_write / office_read（R-13：A2-09）
--     P1 可用：daymind_query_schedule / daymind_create_task / daymind_update_task /
--              daymind_delete_task / daymind_create_habit / daymind_check_habit /
--              daymind_due_reminders（R-13：A5-01/A2-09）
--     P2 高危：code_exec / shell_exec（phase='P2'，is_active=1）
--   is_active 只表达「已登记且对外可见」，**不是**运行时开关；两个 exec 工具是否真能被调用，
--   由 ai-python 的 SANDBOX_ENABLED（L2 容器开关）决定，且每次调用还要过「单步操作许可」面板
--   （超时按拒绝处理，见 contracts/ws/events.md §5.10）。
--   理由：tools 表服务于 agent_tools 绑定关系，Agent 启动时按绑定关系加载可调工具；
--         工作流方法论放 skills/agent_skills，不混进工具白名单。
-- ----------------------------------------------------------------------------
-- 【可重复执行说明】
--   全部使用 INSERT ... ON DUPLICATE KEY UPDATE / INSERT IGNORE，可反复执行；
--   不 DELETE tools/agent_tools，避免清掉个人库里已有的 Agent 工具配置。
--
-- 【字段对齐】仅使用 schema.sql 中 tools 表已存在的字段：
--   tool_code / name / description / parameters / phase / is_active
--   （id 自增、created_at / updated_at 由表默认值自动填充，脚本不显式写入）
--   tool_code 统一为全小写 snake_case；name 为中文；parameters 为可执行语义的 JSON。
--
-- 【关于 phase / is_active 与实际可调用性的关系】
--   is_active=1 表示「已登记到 tools 表并对外呈现为可用」，不代表「立即可被 Agent 调用」。
--   实际可调用性由 ai-python/app/safety/sandbox_guard.py 控制（架构决策记录 §11）：
--     - file_search / file_read / file_write / web_search / web_scrape / system_monitor
--       属只读或产出的低危工具，P1 开放；
--     - code_exec / shell_exec 在 SANDBOX_ENABLED=false 时由 sandbox_guard 拒绝并提示
--       「P2 阶段开放」；SANDBOX_ENABLED=true 时放行到 L2 容器执行，且每次调用前
--       必须过「单步操作许可」（默认超时=拒绝）。
--
-- 【与 HTML 第 9 节的差异】
--   内置技能名 / description / parameters 按数据库设计.html 第 9 节的语义整理；
--   phase / is_active 以本任务依据的 P1落地设计 §4.8 冻结表为准——
--   code_exec 由 P1 调整为 'P2'，并补入 file_write / shell_exec，
--   以与架构决策记录第十一节沙箱策略（P2 起开放 exec 类工具）一致。ADR 是真源，
--   与旧文档冲突时以 ADR 为准；is_active 已于 2026-10-24 通电置 1（见文件头【口径说明】）。
-- ============================================================================

SET NAMES utf8mb4;
USE verbot;

-- 可重复执行：全部使用 ON DUPLICATE KEY UPDATE / INSERT IGNORE 收敛，不再 DELETE 清表。
-- 【注意】不要在这里 DELETE tools/agent_tools：个人库已有 Agent 绑定，清表会丢用户配置。

-- ----------------------------------------------------------------------------
-- 内置技能初始化（共 30 条，全部 is_active=1；依据 P1落地设计 §4.8 冻结表 + 2026-10-24 通电
--   + 2026-11-19 Kwey 知识库集成 + 2026-11-28 R-13 Office/DayMind 补齐）
--   顺序与 §4.8 冻结表一致：
--     P1：file_search / file_read / file_write / system_monitor / web_search / web_scrape
--     P1：kwey_search / kwey_read / kwey_write / kwey_append / kwey_create
--         （外部 Kwey Agent Link REST；写入类走单步许可，risk=write）
--     P1：office_docx_write / office_xlsx_write / office_read
--         （本机 Office 工具链；写后回读校验，仅工作区内）
--     P1：daymind_query_schedule / daymind_create_task / daymind_update_task /
--         daymind_delete_task / daymind_create_habit / daymind_check_habit /
--         daymind_due_reminders（DayMind 本机日程应用，Bearer Key 鉴权）
--     P2：code_exec / shell_exec（高危，运行时由 SANDBOX_ENABLED + 单步许可双重把关）
--   注：本清单必须与 ai-python/app/tools/registry.py 的内置 ToolSpec 一一对应
--       （tests/test_tool_binding.py 会校验差集为 0）。
-- ----------------------------------------------------------------------------
INSERT INTO tools (tool_code, name, description, parameters, phase, is_active) VALUES
(
  'file_search',
  '文件搜索',
  '在指定目录内按名称或通配符检索文件，返回匹配路径与文件元信息（大小、修改时间）。适用场景：定位工程内文件、按类型汇总资料目录、为后续读取确定目标文件。',
  '{"path":"string","pattern":"string","recursive":"boolean"}',
  'P1',
  1
),
(
  'file_read',
  '文件读取',
  '读取本地文件内容并做文本抽取，支持 PDF / Word / Excel / TXT / Markdown。适用场景：分析用户提供的文档、提取表格与正文数据、为总结改写准备素材。',
  '{"path":"string","page":"int"}',
  'P1',
  1
),
(
  'file_write',
  '文件写入',
  '在受限产出目录内新建或覆写文本文件并返回落盘路径与字节数。适用场景：生成报告与数据文件、保存中间结果、把分析结论落盘为可交付产出（产出经回调 Java 落库 outputs）。',
  '{"path":"string","content":"string","mode":"string"}',
  'P1',
  1
),
(
  'file_edit',
  '精确文件编辑',
  '按 old_text → new_text 精确替换文件内容，默认要求唯一命中；支持 replace_all 与期望命中数校验。适用场景：修改代码/配置中的一小段，避免整文件覆盖。',
  '{"path":"string","old_text":"string","new_text":"string","replace_all":"boolean","expected_replacements":"int"}',
  'P1',
  1
),
(
  'apply_patch',
  '补丁应用',
  '应用标准 unified diff（@@ hunk），任一 hunk 上下文不匹配即整体拒绝，不做部分写入。适用场景：多段精确修改、复用代码评审补丁。',
  '{"path":"string","patch":"string"}',
  'P1',
  1
),
(
  'grep',
  '内容检索',
  '按内容或正则检索工作区文本，返回文件、行号、列号与预览；跳过二进制、密钥文件和依赖/构建目录。适用场景：定位报错文本、查找配置项、确认调用点。',
  '{"path":"string","pattern":"string","glob":"string","recursive":"boolean","case_sensitive":"boolean","regex":"boolean","max_results":"int","context_lines":"int"}',
  'P1',
  1
),
(
  'code_search',
  '代码符号检索',
  '按符号名检索定义与引用，返回结构化命中并标记疑似定义行。适用场景：先定位函数/类，再用 file_read/file_edit 精确处理。',
  '{"query":"string","path":"string","language":"string","max_results":"int"}',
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
  'web_search',
  '网页搜索',
  '检索互联网信息并返回标题、摘要与链接列表。适用场景：补充实时事实、查证资料出处、为报告类任务搜集外部素材。',
  '{"query":"string","max_results":"int"}',
  'P1',
  1
),
(
  'web_scrape',
  '网页抓取',
  '抓取指定 URL 的网页内容并抽取标题与正文文本。适用场景：获取指定页面原始内容、为搜索补充正文、抓取需要二次处理的数据页。',
  '{"url":"string"}',
  'P1',
  1
),
(
  'browser',
  '动态浏览器',
  '在联网 Playwright 沙箱中执行动态网页动作：open/click/fill/press/wait/select/check/screenshot/extract。适用场景：JS 渲染页面、登录后操作、填表与截图（高危：需沙箱镜像，且每次调用需人工确认）。',
  '{"actions":"array<object>"}',
  'P2',
  1
),
(
  'office_docx_write',
  'Word 文档生成',
  '按结构化 blocks 在工作区内生成 .docx（标题/段落/列表/表格），支持覆盖控制与写后回读校验（段落/表格逐项比对）。适用场景：把报告与方案沉淀为 Word 文档、把分析结论交付为可编辑文件。',
  '{"path":"string","blocks":"array","title":"string","overwrite":"boolean"}',
  'P1',
  1
),
(
  'office_xlsx_write',
  'Excel 工作簿生成',
  '按 sheets 在工作区内生成 .xlsx（多 sheet/表头/数字/字符串/公式原样），支持覆盖控制与写后回读校验（工作表/单元格逐项比对）。适用场景：把结构化数据与统计结果交付为 Excel、生成多表汇总工作簿。',
  '{"path":"string","sheets":"array","overwrite":"boolean"}',
  'P1',
  1
),
(
  'office_read',
  'Office 文件读取',
  '读取工作区内 .docx（段落/表格）或 .xlsx（单元格，公式返回原文），限制大小/行数/字符数并在截断时显式标注。适用场景：读取用户提供的 Word/Excel 素材、核对工具写出的文档内容。',
  '{"path":"string"}',
  'P1',
  1
),
(
  'code_exec',
  '代码执行',
  '在安全沙箱内动态生成并执行 Python 代码，返回标准输出与异常信息。适用场景：数据清洗与计算、一次性脚本验证、需要程序化处理的中间步骤（高危：需 L2 容器就绪，且每次调用都要人工单步确认）。',
  '{"code":"string","language":"string"}',
  'P2',
  1
),
(
  'shell_exec',
  '命令行执行',
  '在隔离沙箱内执行系统 Shell 命令并返回标准输出与退出码。适用场景：调用外部命令行工具的批处理、环境检查与脚本编排（高危：需 L2 容器就绪，且每次调用都要人工单步确认）。',
  '{"command":"string","cwd":"string"}',
  'P2',
  1
),
(
  'kwey_search',
  'Kwey 知识库搜索',
  '在 Kwey 知识库中搜索笔记（FTS BM25 / hybrid；支持 path:/tag:/file: 操作符）。适用场景：跨笔记找资料、按标签/路径过滤、为写作或整理收集素材。',
  '{"query":"string","limit":"int","mode":"string"}',
  'P1',
  1
),
(
  'kwey_read',
  'Kwey 笔记读取',
  '读取 Kwey 笔记正文（默认 8000 字符，长文按 offset 续读）。适用场景：阅读指定笔记、为改写/摘要准备原文。',
  '{"path":"string","offset":"int","max_chars":"int"}',
  'P1',
  1
),
(
  'kwey_write',
  'Kwey 笔记写入',
  '覆盖写入 Kwey 笔记正文（可带 frontmatter 与 base_mtime 乐观锁）。适用场景：把整理后的内容写回已有笔记（写入类需人工单步确认）。',
  '{"path":"string","content":"string","frontmatter":"object","base_mtime":"number"}',
  'P1',
  1
),
(
  'kwey_append',
  'Kwey 笔记追加',
  '在 Kwey 笔记正文末尾追加文本（原有内容不改）。适用场景：往日记/清单末尾增量记录（写入类需人工单步确认）。',
  '{"path":"string","text":"string"}',
  'P1',
  1
),
(
  'kwey_create',
  'Kwey 笔记新建',
  '在 Kwey 知识库新建笔记（已存在则冲突；content 缺省由 Kwey 生成标题行）。适用场景：把新主题/新结论落成笔记（写入类需人工单步确认）。',
  '{"path":"string","content":"string","frontmatter":"object"}',
  'P1',
  1
),
(
  'daymind_query_schedule',
  '日程查询',
  '查询 DayMind 中指定日期范围的日程与习惯今日打卡状态。适用场景：用户问「今天/明天有什么安排」、规划前先确认已有任务、提醒前核对任务是否存在。',
  '{"date":"string(YYYY-MM-DD，缺省今天)","days":"integer(1-7，缺省1)"}',
  'P1',
  1
),
(
  'daymind_create_task',
  '创建日程任务',
  '在 DayMind 创建任务，可设置重复规则与到点提醒。适用场景：用户说「明天下午三点提醒我开会」「每周一三五晚上七点跑步」。',
  '{"title":"string","date":"string(YYYY-MM-DD)","time_key":"string(HH:mm)","desc":"string","priority":"low|medium|high","repeat_rule":"none|daily|weekdays|weekly","reminder_at":"string(YYYY-MM-DDTHH:mm，可选)"}',
  'P1',
  1
),
(
  'daymind_update_task',
  '调整日程任务',
  '修改 DayMind 已有任务的标题、日期、时间或完成状态。适用场景：用户说「会议改到四点」「这个任务做完了」「推到明天」。',
  '{"task_id":"string","title":"string(可选)","date":"string(可选)","time_key":"string(可选)","completed":"boolean(可选)"}',
  'P1',
  1
),
(
  'daymind_delete_task',
  '删除日程任务',
  '删除 DayMind 中的任务（不可恢复）。适用场景：用户明确说「把明天的聚餐取消掉」；调用前应确认用户意图。',
  '{"task_id":"string"}',
  'P1',
  1
),
(
  'daymind_create_habit',
  '创建习惯',
  '在 DayMind 创建每日习惯（如喝水、阅读、运动）。适用场景：用户说「我想每天打一小时篮球」「帮我养成读书习惯」。',
  '{"name":"string","icon":"Droplets|BookOpen|Dumbbell|Moon|Pill|PenLine|Apple|Bike","color":"blue|purple|green|rose|slate"}',
  'P1',
  1
),
(
  'daymind_check_habit',
  '习惯打卡',
  '按习惯名在 DayMind 打卡或取消打卡。适用场景：用户说「帮我打卡喝水」「今天阅读完成了」。',
  '{"habit":"string","date":"string(可选)","checked":"boolean(可选，省略为切换)"}',
  'P1',
  1
),
(
  'daymind_due_reminders',
  '待提醒日程',
  '拉取未来 N 分钟内到点的未完成任务，供 Verbot 做桌面通知或语音播报。适用场景：常驻轮询（建议每分钟一次，窗口 2 分钟）。',
  '{"window_minutes":"integer(默认15)"}',
  'P1',
  1
),
(
  'ask_user',
  '向用户追问',
  '信息不足时发结构化澄清卡（最多 3 问，可带选项与跳过默认值）并等待用户作答。适用场景：缺少目标路径、范围、偏好或确认项，且无法从工作区自行查证。',
  '{"questions":"array<object>","question":"string","context":"string"}',
  'P1',
  1
),
(
  'todo',
  '任务待办状态',
  '维护当前长任务的待办/计划状态（list/write/add/update/clear），Redis 持久化，跨轮次可恢复。适用场景：多步长任务、需要持续追踪完成度与阻塞项。',
  '{"action":"string","items":"array<object>","id":"string","status":"string","content":"string"}',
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
-- 演示数据（P1 演示用；依据 ADR v1.7 纠正项 C2 / D36 与 P1落地设计 §4.8）
-- ----------------------------------------------------------------------------
-- 目的：让 P1 标志性演示「帮我看看桌面上有哪些 PDF 文件」能通过沙箱白名单——
--       安全边界由【数据配置】决定，禁止为此放宽 sandbox_guard 白名单。
-- 组成：1 个演示用户 + 1 个演示 API Key（占位）+ 1 个演示 Agent
--       + 30 条技能绑定（= tools 全量；含精确编辑/检索、Browser、Ask/Todo、Kwey/Office/DayMind）；
--         运行时由沙箱门禁 + 单步许可把关，Kwey 写入类 risk=write）
--       + 1 条 user_settings。
-- 依据：
--   · 纠正项 C2：~/Desktop、~/Documents、~/Downloads 不进全局白名单；
--     改为把演示 Agent 的 workspace_path 指向可演示目录。
--   · D36：工作区白名单随 Agent 配置（agent_configs.workspace_path）。
--   · P1落地设计 §4.8：P1 可用技能为 file_search / file_read / file_write /
--     system_monitor / web_search / web_scrape 共 6 条；2026-11-19 起追加
--     kwey_search / kwey_read / kwey_write / kwey_append / kwey_create 共 11 条；
--     2026-11-28 R-13 起再追加 Office 3 + DayMind 7，共 21 条 P1 + 2 条 P2。
-- ----------------------------------------------------------------------------
-- 约束与安全说明：
--   · agent_configs.api_key_id 为 NOT NULL 且外键 fk_agent_configs_api_key_id
--     （ON DELETE RESTRICT），因此演示 Agent 必须有一个 api_keys 父行。
--   · 演示用户仅作外键父行，不用于真实登录；password_hash 为 BCrypt(cost=10) 的
--     【演示占位哈希】（对应一个固定演示口令，见 T5 报告；明文口令不落在本文件），
--     正式环境必须修改或删除。
--   · api_keys.encrypted_key 为【明确的演示占位】字符串，不是真实密文，
--     需用 Java CryptoConfig 的 AES-256-GCM 加密真实 Key 后替换。
--   · workspace_path 写【占位值 C:/Users/Public/VerbotDemo】：SQL 无法得知本机仓库
--     绝对路径，导入后请执行 scripts/setup-demo.ps1 改写成仓库内 demo-workspace/
--     的绝对路径（不改写就过不了沙箱 must_exist 校验）。
-- 幂等：不再 DELETE 演示用户/API Key（可能已被其他表或用户创建的 Agent 引用，
--       删除会触发 RESTRICT 外键失败或误删数据），改用 UPSERT / NOT EXISTS 收敛。
-- ============================================================================

-- 演示用户（仅作演示 Agent 的外键父行）
INSERT INTO users (username, password_hash, phone, phone_code, email, status, is_deleted)
VALUES (
  'demo',
  '$2b$10$yyH6o9P3FXhUnpjsW75Up.uhxLlx4wfAn1rjL/Lboc9mxY6U/z8wO',
  '13800000000',
  '+86',
  'demo@example.com',
  1,
  0
)
ON DUPLICATE KEY UPDATE
  status     = VALUES(status),
  is_deleted = VALUES(is_deleted);

-- 演示 API Key（占位，供演示 Agent 的 api_key_id 外键引用；is_active=0 表示非可用密钥）
INSERT INTO api_keys (user_id, provider, alias, encrypted_key, key_mask, model_name, is_active)
SELECT
  u.id,
  'bailian',
  '演示密钥（占位）',
  'bgYjX3uVJaiVbYNRzTWa5CpelkTxMXIkSgBPe1Yk1Q9ylb+OepgzkQ/LVDw+hoSKZaLE9w==',
  'sk-demo-****',
  'qwen-plus',
  0
FROM users u
WHERE u.username = 'demo'
  AND NOT EXISTS (
    SELECT 1 FROM api_keys k WHERE k.user_id = u.id AND k.key_mask = 'sk-demo-****'
  );

-- 工具风险分级（用于折叠/审批展示；执行安全仍由权限模式与工具门禁约束）
UPDATE tools SET risk_level = 'low' WHERE tool_code IN (
  'file_search','file_read','grep','code_search','system_monitor','web_search','web_scrape',
  'office_read','kwey_search','kwey_read','daymind_query_schedule','daymind_due_reminders',
  'ask_user','todo'
);
UPDATE tools SET risk_level = 'high' WHERE tool_code IN (
  'file_write','file_edit','apply_patch','browser','code_exec','shell_exec','kwey_write','kwey_create'
);
UPDATE tools SET risk_level = 'medium' WHERE tool_code IN (
  'kwey_append','office_docx_write','office_xlsx_write','daymind_create_task',
  'daymind_update_task','daymind_delete_task','daymind_create_habit','daymind_check_habit'
);

-- 工作流技能（方法论层；本身不执行，只注入 system prompt，依赖 tools 完成动作）
INSERT INTO skills (skill_code, name, description, trigger_text, workflow, constraints, required_tools, phase, is_active) VALUES
(
  'frontend_design',
  '前端设计',
  '生成有辨识度的生产级前端界面：排版、色彩、布局、动效与可运行代码。',
  '用户要求做页面、组件、落地页、仪表盘，或要求修复“AI 味/模板感”界面时。',
  '1. 先确认目标用户、场景、现有设计系统与不可改约束；
2. 给出视觉方向与信息架构，再动手；
3. 用真实可运行代码实现（HTML/CSS/JS 或项目已有框架）；
4. 检查响应式、可访问性、焦点态与动效降级；
5. 交付前在真实渲染环境复核。',
  '禁止只给设计描述不给代码；禁止引入项目未使用的第二套设计系统；不得牺牲可读性与可访问性换取视觉效果；必须复用项目已有设计令牌。',
  '["file_search","file_read","file_write","code_exec","shell_exec"]',
  'P1', 1
),
(
  'desktop_agent_ui',
  '桌面 Agent UI',
  '设计/实现/审查桌面 Agent 外壳、会话流、输入框、工具反馈与工作区布局。',
  '用户要做或修桌面 Agent 工作台、会话状态、工具执行反馈、多窗口与输入法体验时。',
  '1. 先识别现有组件系统与窗口约束；
2. 明确任务生命周期与三态（执行中/暂停/失败）；
3. 设计渐进披露：结论常显、证据可展开、原始输出折叠；
4. 处理滚动、阴影裁切、IME 与焦点；
5. 用真实窗口/真实交互验收。',
  '不得引入第二套组件库；失败与阻断必须外露；输入框不得因流式更新丢焦点；动效必须支持 reduced-motion。',
  '["file_search","file_read","file_write","code_exec"]',
  'P1', 1
),
(
  'product_manager',
  '产品经理工作流',
  'PRD、用户故事、竞品分析、路线图、SaaS 指标与产品决策评审。',
  '用户要求写/评审 PRD、拆用户故事、做竞品分析、优先级、路线图或产品指标诊断时。',
  '1. 先明确决策目标与受众；
2. 区分事实、假设与未知；
3. 用模板组织问题/机会/方案/指标；
4. 给出取舍与反模式；
5. 输出可执行下一步。',
  '所有结论必须标注假设；不得编造数据；必须显式写出权衡；优先给出决策而非堆模板。',
  '["file_read","file_write","office_docx_write","web_search","web_scrape"]',
  'P1', 1
),
(
  'resume_copilot',
  '简历打磨与定制',
  '从结构化经历源出发，按 JD 生成不矛盾、可复用的定制简历。',
  '用户要创建/优化/定制简历、按 JD 调整、去 AI 味或做 ATS 关键词对齐时。',
  '1. 先建立唯一事实来源（经历源）；
2. 解析 JD 与规则；
3. 从经历源取材生成专用版本；
4. 逐句纠偏、去 AI 味、检查版式与 ATS；
5. 交付前人工确认。',
  '禁止编造经历；所有版本必须来自同一经历源；不得跨版本新增事实；敏感背景按用户配置脱敏。',
  '["file_read","file_write","office_docx_write"]',
  'P1', 1
)
ON DUPLICATE KEY UPDATE
  name           = VALUES(name),
  description    = VALUES(description),
  trigger_text   = VALUES(trigger_text),
  workflow       = VALUES(workflow),
  constraints    = VALUES(constraints),
  required_tools = VALUES(required_tools),
  phase          = VALUES(phase),
  is_active      = VALUES(is_active);

-- 演示 Agent（P1 文件助手；workspace_path 指向本机真实存在的目录）
INSERT INTO agent_configs (
  user_id, name, role_description, system_prompt, api_key_id, model_name,
  max_turns, memory_enabled, temperature, workspace_path, status, is_deleted, expire_at
)
SELECT
  u.id,
  '百炼助手',
  'P1 演示用的文件助手 Agent：帮助用户检索、读取与整理本地工作区内的文件。',
  '你是一个本地文件助手。用户会让你查看工作区内的文件并做整理。请先使用 file_search 定位文件，再用 file_read 读取内容；所有文件操作都必须限制在 workspace_path 指定的目录内。',
  k.id,
  'qwen-plus',
  20,
  1,
  0.70,
  'C:/Users/Public/VerbotDemo',
  'idle',
  0,
  NULL
FROM users u
JOIN api_keys k ON k.user_id = u.id AND k.key_mask = 'sk-demo-****'
WHERE u.username = 'demo'
  AND NOT EXISTS (
    SELECT 1 FROM agent_configs a WHERE a.user_id = u.id AND a.name = '百炼助手'
  );

-- 演示 Agent 技能绑定（30 条全绑：tools 全量；含精确编辑/检索、Browser、Ask/Todo、Kwey/Office/DayMind；
--   2026-10-24 起含 exec 类高危工具，2026-11-28 R-13 补齐 Office/DayMind）
-- 依据 P1落地设计 §4.8 + 2026-10-24 通电：`_select_enabled_skill_specs` 取的是
--   agent_skills 绑定 ∩ registry 已启用，只把 is_active 改成 1 而不绑定，exec 工具
--   在运行时依然拿不到 —— 这就是「护栏装好了没通电」。
-- 通电后的实际防线有两道，都不在绑定这一层：
--   · SANDBOX_ENABLED=false 时 sandbox_guard 直接拒绝（提示「P2 阶段开放」）；
--   · =true 时每次调用都要过「单步操作许可」面板，默认超时即拒绝（events.md §5.10）。
-- uk_agent_skills_agent_id_skill_id 保证幂等，INSERT IGNORE 防重。
INSERT IGNORE INTO agent_tools (agent_id, tool_id)
SELECT a.id, t.id
FROM agent_configs a
JOIN tools t ON t.is_active = 1
WHERE a.name = '百炼助手'
  AND a.user_id = (SELECT id FROM users WHERE username = 'demo');

-- 演示用户设置（播报开关 / 音量 / 播报场景 / 主题 / 语言 / 工作区白名单）
-- uk_user_settings_user_id 一对一；tts_scenes / workspace_paths 按 schema 的 JSON 字段给合理默认值。
-- workspace_paths 亦写占位值，同样由 scripts/setup-demo.ps1 改写为仓库内 demo-workspace/ 绝对路径。
INSERT INTO user_settings (user_id, tts_enabled, tts_volume, tts_scenes, theme, language, workspace_paths)
SELECT
  id,
  1,
  80,
  '{"error":true,"waiting_input":true,"done":false,"status_change":true}',
  'dark',
  'zh-CN',
  '["C:/Users/Public/VerbotDemo"]'
FROM users
WHERE username = 'demo'
ON DUPLICATE KEY UPDATE
  tts_enabled     = VALUES(tts_enabled),
  tts_volume      = VALUES(tts_volume),
  tts_scenes      = VALUES(tts_scenes),
  theme           = VALUES(theme),
  language        = VALUES(language),
  workspace_paths = VALUES(workspace_paths);

-- ============================================================================
-- 校验（tools 执行后应返回 30 行；演示数据应各返回 1 行）
-- ============================================================================
-- SELECT id, tool_code, name, phase, is_active FROM tools ORDER BY tool_code;
-- SELECT id, username FROM users WHERE username = 'demo';
-- SELECT id, name, workspace_path FROM agent_configs WHERE name = '百炼助手';
-- SELECT COUNT(*) AS bound FROM agent_tools WHERE agent_id = (
--   SELECT id FROM agent_configs WHERE name = '百炼助手'
--     AND user_id = (SELECT id FROM users WHERE username = 'demo'));
-- SELECT * FROM user_settings WHERE user_id = (SELECT id FROM users WHERE username = 'demo');
-- ============================================================================
-- 脚本结束（seed.sql）
-- ============================================================================