-- ============================================================================
-- seed-daymind-skills.sql — 登记 DayMind 日程编排技能并绑定到 Agent
--
-- 用途  ：把 ai-python/app/tools/daymind_tools.py 的 7 个执行层工具写入 skills 表，
--         并绑定到现有 Agent，让 LangGraph 的 tool calling 能真正调用它们。
-- 依据  ：doc/DayMind接入说明.md
--         app/tools/registry.py（ToolSpec 元数据）
--         schema.sql 表 5 skills / 表 6 agent_skills
-- 执行  ：mysql -u<user> -p<pass> verbot < database/seed-daymind-skills.sql
-- 幂等  ：ON DUPLICATE KEY UPDATE + INSERT IGNORE，可重复执行
-- 注意  ：UNIQUE(skill_code)；绑定按 agent_id + skill_id 去重，不会重复插入
-- ============================================================================

INSERT INTO skills (skill_code, name, description, parameters, phase, is_active) VALUES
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
)
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  description = VALUES(description),
  parameters = VALUES(parameters),
  phase = VALUES(phase),
  is_active = VALUES(is_active);

-- 绑定到所有未删除的 Agent（如只想绑给某个 Agent，把 WHERE 改成 a.id = ?）
INSERT IGNORE INTO agent_skills (agent_id, skill_id)
SELECT a.id, s.id
FROM agent_configs a
JOIN skills s ON LEFT(s.skill_code, 8) = 'daymind_'
WHERE a.is_deleted = 0;
