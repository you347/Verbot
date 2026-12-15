-- ============================================================================
-- R-13 · Office/DayMind 工具绑定（skills 目录补齐 + demo/默认 Agent 绑定）
-- ============================================================================
-- 日期   ：2026-11-28
-- 依据   ：doc/电子规划/ag/cards/R-13-TOOL-BINDING.md（A5-01 / A2-09）
--          doc/audit_2026-11-27/A2-report.md §A2-09（10 个工具已注册但不在 skills 目录）
-- 范围（只增不改，数据迁移）：
--   1) 幂等补齐 10 条 skills：Office 3 + DayMind 7
--        office_docx_write / office_xlsx_write / office_read
--        daymind_query_schedule / daymind_create_task / daymind_update_task /
--        daymind_delete_task / daymind_create_habit / daymind_check_habit /
--        daymind_due_reminders
--      字段：skill_code / name / description / parameters / phase / is_active；
--      phase 与 ai-python/app/tools/registry.py 的 ToolSpec.phase 保持一致（全部 P1）。
--   2) 为 demo/默认 Agent 补绑定（INSERT IGNORE，仅新增缺失行）：
--      · demo 用户的全部未删除 Agent（仓库 seed.sql 的「百炼助手」即默认 Agent）；
--      · 若库中不存在 demo 用户（非本仓库演示库），退化为按默认 Agent 名
--        '百炼助手' 匹配未删除 Agent（仍只补绑定，不改/不删既有绑定）。
--   3) **不覆盖用户自定义**：不 DELETE、不 UPDATE agent_skills；已存在的绑定原样保留，
--      用户为其它 Agent 自行绑定的技能也不受影响。
-- 幂等：
--   · skills 以 uk_skills_skill_code 为幂等键，ON DUPLICATE KEY UPDATE 收敛到同一状态；
--   · agent_skills 以 uk_agent_skills_agent_id_skill_id 为幂等键，INSERT IGNORE 防重；
--   · 重复执行不会新增行、不会报主键冲突。
-- 与既有种子的关系：
--   · DayMind 7 条的文本/参数与 database/seed-daymind-skills.sql **逐字一致**，
--     两个脚本交替执行不会互相覆盖出漂移；本迁移不采用该脚本「绑定全部 Agent」的口径。
--   · Office 3 条为新增，root seed.sql 已同步（新库直接 schema.sql + seed.sql 即可）。
-- 明确不做：
--   · 不改 schema.sql、不改工具实现、不改 orchestrator/权限/Java/前端；
--   · 不给所有 Agent 强绑工具（只补 demo/默认 Agent）；
--   · 不改 skills 表的列/索引，不删除任何既有技能。
-- 执行纪律：
--   - 本脚本**未**在共享 MySQL 3307 上执行；由主控备份后统一执行一次；
--   - 执行前基线：SELECT COUNT(*) FROM skills; / SELECT COUNT(*) FROM agent_skills;
--   - 执行后校验：下方「校验」段的 SQL 应返回 10 / 10（或按 Agent 数量倍数）。
-- 回滚：见同目录 2026-11-28_tool_bindings_rollback.sql。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- 1) skills：Office 3 + DayMind 7（共 10 条，全部 is_active=1 / phase=P1）
--    DayMind 7 条与 seed-daymind-skills.sql 保持逐字一致（见文件头说明）。
-- ----------------------------------------------------------------------------
-- ----------------------------------------------------------------------------
-- fresh-schema 兼容（2026-12-15）
-- 新版 schema.sql 的 skills 表已是「工作流技能」表（无 parameters 列）；
-- 只有旧结构（skills 实为工具表、含 parameters）才执行下面的工具补齐与绑定，
-- 避免新库全量迁移报 1054 Unknown column；对旧库行为与原脚本逐句一致。
-- ----------------------------------------------------------------------------
SET @has_skills_parameters := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'skills'
    AND COLUMN_NAME = 'parameters'
);
SET @legacy_tool_skills := IF(@has_skills_parameters > 0,
  'INSERT INTO skills (skill_code, name, description, parameters, phase, is_active) VALUES
(
  ''office_docx_write'',
  ''Word 文档生成'',
  ''按结构化 blocks 在工作区内生成 .docx（标题/段落/列表/表格），支持覆盖控制与写后回读校验（段落/表格逐项比对）。适用场景：把报告与方案沉淀为 Word 文档、把分析结论交付为可编辑文件。'',
  ''{"path":"string","blocks":"array","title":"string","overwrite":"boolean"}'',
  ''P1'',
  1
),
(
  ''office_xlsx_write'',
  ''Excel 工作簿生成'',
  ''按 sheets 在工作区内生成 .xlsx（多 sheet/表头/数字/字符串/公式原样），支持覆盖控制与写后回读校验（工作表/单元格逐项比对）。适用场景：把结构化数据与统计结果交付为 Excel、生成多表汇总工作簿。'',
  ''{"path":"string","sheets":"array","overwrite":"boolean"}'',
  ''P1'',
  1
),
(
  ''office_read'',
  ''Office 文件读取'',
  ''读取工作区内 .docx（段落/表格）或 .xlsx（单元格，公式返回原文），限制大小/行数/字符数并在截断时显式标注。适用场景：读取用户提供的 Word/Excel 素材、核对工具写出的文档内容。'',
  ''{"path":"string"}'',
  ''P1'',
  1
),
(
  ''daymind_query_schedule'',
  ''日程查询'',
  ''查询 DayMind 中指定日期范围的日程与习惯今日打卡状态。适用场景：用户问「今天/明天有什么安排」、规划前先确认已有任务、提醒前核对任务是否存在。'',
  ''{"date":"string(YYYY-MM-DD，缺省今天)","days":"integer(1-7，缺省1)"}'',
  ''P1'',
  1
),
(
  ''daymind_create_task'',
  ''创建日程任务'',
  ''在 DayMind 创建任务，可设置重复规则与到点提醒。适用场景：用户说「明天下午三点提醒我开会」「每周一三五晚上七点跑步」。'',
  ''{"title":"string","date":"string(YYYY-MM-DD)","time_key":"string(HH:mm)","desc":"string","priority":"low|medium|high","repeat_rule":"none|daily|weekdays|weekly","reminder_at":"string(YYYY-MM-DDTHH:mm，可选)"}'',
  ''P1'',
  1
),
(
  ''daymind_update_task'',
  ''调整日程任务'',
  ''修改 DayMind 已有任务的标题、日期、时间或完成状态。适用场景：用户说「会议改到四点」「这个任务做完了」「推到明天」。'',
  ''{"task_id":"string","title":"string(可选)","date":"string(可选)","time_key":"string(可选)","completed":"boolean(可选)"}'',
  ''P1'',
  1
),
(
  ''daymind_delete_task'',
  ''删除日程任务'',
  ''删除 DayMind 中的任务（不可恢复）。适用场景：用户明确说「把明天的聚餐取消掉」；调用前应确认用户意图。'',
  ''{"task_id":"string"}'',
  ''P1'',
  1
),
(
  ''daymind_create_habit'',
  ''创建习惯'',
  ''在 DayMind 创建每日习惯（如喝水、阅读、运动）。适用场景：用户说「我想每天打一小时篮球」「帮我养成读书习惯」。'',
  ''{"name":"string","icon":"Droplets|BookOpen|Dumbbell|Moon|Pill|PenLine|Apple|Bike","color":"blue|purple|green|rose|slate"}'',
  ''P1'',
  1
),
(
  ''daymind_check_habit'',
  ''习惯打卡'',
  ''按习惯名在 DayMind 打卡或取消打卡。适用场景：用户说「帮我打卡喝水」「今天阅读完成了」。'',
  ''{"habit":"string","date":"string(可选)","checked":"boolean(可选，省略为切换)"}'',
  ''P1'',
  1
),
(
  ''daymind_due_reminders'',
  ''待提醒日程'',
  ''拉取未来 N 分钟内到点的未完成任务，供 Verbot 做桌面通知或语音播报。适用场景：常驻轮询（建议每分钟一次，窗口 2 分钟）。'',
  ''{"window_minutes":"integer(默认15)"}'',
  ''P1'',
  1
)
ON DUPLICATE KEY UPDATE
  name        = VALUES(name),
  description = VALUES(description),
  parameters  = VALUES(parameters),
  phase       = VALUES(phase),
  is_active   = VALUES(is_active)',
  'SELECT 1'
);
PREPARE stmt FROM @legacy_tool_skills;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- ----------------------------------------------------------------------------
-- 2) 绑定 demo/默认 Agent（仅 INSERT IGNORE；既有个性化绑定一律保留）
--    「默认 Agent」在本仓库 = seed.sql 创建的 demo 用户「百炼助手」；
--    skills 表没有「默认」标记，故采用「demo 用户优先、缺 demo 时按默认名兜底」。
--    不绑定其它用户的 Agent，避免给所有 Agent 强绑工具。
-- ----------------------------------------------------------------------------
SET @legacy_tool_binding := IF(@has_skills_parameters > 0,
  'INSERT IGNORE INTO agent_skills (agent_id, skill_id)
SELECT a.id, s.id
FROM agent_configs a
JOIN skills s ON s.skill_code IN (
  ''office_docx_write'', ''office_xlsx_write'', ''office_read'',
  ''daymind_query_schedule'', ''daymind_create_task'', ''daymind_update_task'',
  ''daymind_delete_task'', ''daymind_create_habit'', ''daymind_check_habit'',
  ''daymind_due_reminders''
)
WHERE a.is_deleted = 0
  AND (
    a.user_id = (SELECT id FROM users WHERE username = ''demo'')
    OR (
      a.name = ''百炼助手''
      AND NOT EXISTS (SELECT 1 FROM users WHERE username = ''demo'')
    )
  )',
  'SELECT 1'
);
PREPARE stmt FROM @legacy_tool_binding;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- ----------------------------------------------------------------------------
-- 校验（人工执行；非迁移逻辑）
-- ----------------------------------------------------------------------------
-- 1) 10 条技能全部登记且 phase=P1/is_active=1：
-- SELECT skill_code, phase, is_active FROM skills
--  WHERE skill_code IN (
--    'office_docx_write','office_xlsx_write','office_read',
--    'daymind_query_schedule','daymind_create_task','daymind_update_task',
--    'daymind_delete_task','daymind_create_habit','daymind_check_habit',
--    'daymind_due_reminders')
--  ORDER BY skill_code;
-- 2) demo 默认 Agent 的 10 条绑定：
-- SELECT s.skill_code FROM agent_skills ak
--  JOIN agent_configs a ON a.id = ak.agent_id
--  JOIN skills s ON s.id = ak.skill_id
--  JOIN users u ON u.id = a.user_id
-- WHERE u.username = 'demo' AND a.is_deleted = 0
--   AND (s.skill_code LIKE 'office\_%' OR s.skill_code LIKE 'daymind\_%');
-- 3) 幂等复核：整段脚本再执行一次后，1)/2) 行数不变、无新增行。
-- ============================================================================