/**
 * 产品宣传视频 · 真实前端 UI 截图的 HTTP 演示数据编排。
 * 说明：不改动 Verbot 前端任何源码；仅在 Playwright 中拦截 API 请求并返回真实契约 DTO。
 * 场景主线：产品负责人「林晓」在 Verbot 上打理「Q1 新品发布」与「竞品动态」。
 */

const NOW = new Date().toISOString()
const minsAgo = (m) => new Date(Date.now() - m * 60000).toISOString()
const inMins = (m) => new Date(Date.now() + m * 60000).toISOString()

export const PROFILE = {
  id: 1,
  user_id: 1,
  username: 'linxiao',
  nickname: '林晓',
  email: 'linxiao@verbot.ai',
  avatar_url: null,
  role: 'admin',
  status: 'active',
  default_permission: 'workspace_write',
  created_at: '2026-09-01T09:00:00+08:00',
  updated_at: NOW,
}

export const PROJECTS = [
  {
    id: 1,
    name: 'Q1 新品发布',
    workspace_path: 'D:\\Work\\q1-launch',
    folders: [{ path: 'D:\\Work\\q1-launch', primary: true }],
    folders_version: 1,
    pinned: true,
    archived: false,
    is_inbox: false,
    session_count: 3,
    last_message_at: minsAgo(2),
    created_at: '2026-12-01T09:00:00+08:00',
    updated_at: minsAgo(2),
  },
  {
    id: 2,
    name: '竞品与市场洞察',
    workspace_path: 'D:\\Work\\market-insight',
    folders: [{ path: 'D:\\Work\\market-insight', primary: true }],
    folders_version: 1,
    pinned: false,
    archived: false,
    is_inbox: false,
    session_count: 2,
    last_message_at: minsAgo(35),
    created_at: '2026-11-12T09:00:00+08:00',
    updated_at: minsAgo(35),
  },
]

export const AGENTS = [
  {
    id: 1,
    name: '项目统筹',
    role_description: '拆解目标、协调子任务、汇总交付周报',
    status: 'running',
    last_run_at: minsAgo(1),
    is_deleted: false,
    memory_enabled: true,
    max_context_tokens: 128000,
    avatar_type: 'bot',
    avatar_color: '#9B91F7',
    created_at: '2026-10-01T09:00:00+08:00',
    model_id: 1,
    model_name: 'deepseek-chat',
  },
  {
    id: 2,
    name: '市场情报员',
    role_description: '跟踪竞品定价、官网更新与行业动态，提炼关键信号',
    status: 'running',
    last_run_at: minsAgo(1),
    is_deleted: false,
    memory_enabled: true,
    max_context_tokens: 128000,
    avatar_type: 'bot',
    avatar_color: '#52C9A0',
    created_at: '2026-10-05T09:00:00+08:00',
    model_id: 1,
    model_name: 'deepseek-chat',
  },
  {
    id: 3,
    name: '文档与简报',
    role_description: '生成 Word 周报、Excel 对比表与汇报幻灯片',
    status: 'idle',
    last_run_at: minsAgo(12),
    is_deleted: false,
    memory_enabled: true,
    max_context_tokens: 128000,
    avatar_type: 'bot',
    avatar_color: '#6BA6FF',
    created_at: '2026-10-08T09:00:00+08:00',
    model_id: 1,
    model_name: 'deepseek-chat',
  },
  {
    id: 4,
    name: '桌面执行助手',
    role_description: '处理本地文件归档、表格整理与定时例行任务',
    status: 'idle',
    last_run_at: minsAgo(95),
    is_deleted: false,
    memory_enabled: true,
    max_context_tokens: 128000,
    avatar_type: 'bot',
    avatar_color: '#F0B35E',
    created_at: '2026-10-11T09:00:00+08:00',
    model_id: 1,
    model_name: 'deepseek-chat',
  },
]

export const AGENT_DETAILS = Object.fromEntries(
  AGENTS.map((a) => [
    a.id,
    {
      ...a,
      system_prompt: '你是 Verbot 团队成员，按用户目标主动拆解并交付结果。',
      api_key_id: 1,
      api_key_alias: '默认百炼 Key',
      max_turns: 24,
      thinking_level: 'medium',
      temperature: 0.4,
      workspace_path: 'D:\\Work\\q1-launch',
      expire_at: null,
      tools: [
        { id: 1, tool_code: 'web_search', name: '联网检索', risk_level: 'low' },
        { id: 2, tool_code: 'file_read', name: '文件读取', risk_level: 'low' },
        { id: 3, tool_code: 'office_docx_write', name: '生成 Word', risk_level: 'medium' },
      ],
      skills: [{ id: 1, skill_code: 'weekly-report', name: '周报生成' }],
      mcp_server_ids: [],
      task_count: 18 + a.id * 7,
    },
  ])
)

export const AGENTS_STATUS = {
  agents: [
    { agent_id: 1, name: '项目统筹', status: 'running', task_id: 1024, current_task_title: '整理本周进展与竞品对比周报', updated_at: minsAgo(1) },
    { agent_id: 2, name: '市场情报员', status: 'running', task_id: 1025, current_task_title: '核查竞品 Pro 版降价与套餐权益', updated_at: minsAgo(1) },
    { agent_id: 3, name: '文档与简报', status: 'idle', task_id: null, updated_at: minsAgo(12) },
    { agent_id: 4, name: '桌面执行助手', status: 'idle', task_id: null, updated_at: minsAgo(95) },
  ],
}

export const MODELS = [
  {
    id: 1,
    api_key_id: 1,
    provider: 'bailian',
    model_name: 'deepseek-chat',
    display_name: 'DeepSeek V3.2 · 默认',
    base_url: null,
    context_window: 128000,
    supports_vision: false,
    enable_thinking: true,
    thinking_mode: 'enable_thinking',
    thinking_levels: ['off', 'low', 'medium', 'high'],
    thinking_budget_max: null,
    is_active: true,
    sort_order: 1,
    created_at: '2026-10-01T09:00:00+08:00',
  },
  {
    id: 2,
    api_key_id: 1,
    provider: 'bailian',
    model_name: 'qwen3.5-plus',
    display_name: 'Qwen3.5 Plus',
    base_url: null,
    context_window: 262144,
    supports_vision: true,
    enable_thinking: true,
    thinking_mode: 'thinking_budget',
    thinking_levels: ['off', 'medium', 'high'],
    thinking_budget_max: 8192,
    is_active: true,
    sort_order: 2,
    created_at: '2026-10-01T09:00:00+08:00',
  },
]

export const SESSIONS = [
  {
    session_id: 'sess-weekly',
    title: '新品例会复盘与本周周报',
    agent_id: 1,
    project_id: 1,
    workspace_path: 'D:\\Work\\q1-launch',
    status: 'active',
    pinned: true,
    last_task_id: 1024,
    last_task_status: 'running',
    task_count: 2,
    message_count: 4,
    last_message_at: minsAgo(1),
    created_at: minsAgo(30),
    updated_at: minsAgo(1),
  },
  {
    session_id: 'sess-team',
    title: 'Q1 新品上市方案协同',
    agent_id: 1,
    project_id: 1,
    workspace_path: 'D:\\Work\\q1-launch',
    status: 'active',
    pinned: false,
    last_task_id: 1030,
    last_task_status: 'running',
    task_count: 4,
    message_count: 6,
    last_message_at: minsAgo(3),
    created_at: minsAgo(120),
    updated_at: minsAgo(3),
  },
  {
    session_id: 'sess-pricing',
    title: '竞品 Pro 版调价影响分析',
    agent_id: 2,
    project_id: 2,
    workspace_path: 'D:\\Work\\market-insight',
    status: 'active',
    pinned: false,
    last_task_id: 1020,
    last_task_status: 'done',
    task_count: 1,
    message_count: 2,
    last_message_at: minsAgo(35),
    created_at: minsAgo(50),
    updated_at: minsAgo(35),
  },
]

export const TASK_LIST = [
  { id: 1024, agent_id: 1, session_id: 'sess-weekly', title: '整理本周例会复盘与竞品对比周报', status: 'running', stage: 'working', command_mode: 'action', input_type: 'text', pinned: true, created_at: minsAgo(3), updated_at: minsAgo(1), started_at: minsAgo(3), completed_at: null },
  { id: 1025, agent_id: 2, session_id: 'sess-weekly', parent_task_id: 1024, title: '核查 5 家竞品最新定价与套餐权益', status: 'running', stage: 'working', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(2), updated_at: minsAgo(1), started_at: minsAgo(2), completed_at: null },
  { id: 1030, agent_id: 1, session_id: 'sess-team', title: 'Q1 新品上市方案：渠道、物料与排期', status: 'running', stage: 'working', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(5), updated_at: minsAgo(1), started_at: minsAgo(5), completed_at: null },
  { id: 1031, agent_id: 2, session_id: 'sess-team', parent_task_id: 1030, title: '收集目标渠道近 30 天投放基准', status: 'running', stage: 'working', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(4), updated_at: minsAgo(1), started_at: minsAgo(4), completed_at: null },
  { id: 1032, agent_id: 3, session_id: 'sess-team', parent_task_id: 1030, title: '起草上市发布会主视觉文案与媒体通稿', status: 'running', stage: 'working', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(4), updated_at: minsAgo(1), started_at: minsAgo(4), completed_at: null },
  { id: 1020, agent_id: 2, session_id: 'sess-pricing', title: '竞品 Pro 版调价影响分析', status: 'done', stage: 'ended', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(45), updated_at: minsAgo(35), started_at: minsAgo(45), completed_at: minsAgo(35) },
  { id: 1018, agent_id: 4, session_id: null, title: '整理桌面下载目录并按项目归档', status: 'done', stage: 'ended', command_mode: 'action', input_type: 'voice', pinned: false, created_at: minsAgo(190), updated_at: minsAgo(184), started_at: minsAgo(190), completed_at: minsAgo(184) },
  { id: 1028, agent_id: 1, session_id: 'sess-team', title: '确认续约客户报价调整幅度（5% 还是 8%）', status: 'waiting_input', stage: 'person/answer', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(16), updated_at: minsAgo(12), started_at: minsAgo(16), completed_at: null },
  { id: 1029, agent_id: 3, session_id: 'sess-pricing', title: 'Q2 品牌发布会执行计划确认', status: 'planning', stage: 'working', command_mode: 'action', input_type: 'text', pinned: false, created_at: minsAgo(28), updated_at: minsAgo(24), started_at: minsAgo(28), completed_at: null },
]

function taskDetail(base) {
  return {
    ...base,
    workspace_path: 'D:\\Work\\q1-launch',
    attachments: [],
    error_message: null,
    retry_count: 0,
    token_budget: null,
    tokens_used: 18420,
    budget_exceeded: false,
    ...base.overrides,
    overrides: undefined,
  }
}

export const TASK_DETAILS = {
  1024: taskDetail({
    ...TASK_LIST[0],
    input_text: '整理本周例会复盘，顺手对比一下竞品 Pro 版最新价格，五点前给我一份周报。',
    input_type: 'voice',
    result_summary: null,
    overrides: {
      plan_steps: [
        { order: 1, description: '提取例会录音转写中的决议、负责人与截止日期', tool: 'file_read' },
        { order: 2, description: '联网核查 5 家竞品 Pro 版最新价格与套餐变化', tool: 'web_search' },
        { order: 3, description: '汇总本周进展、风险与下周计划，生成周报初稿', tool: 'office_docx_write' },
      ],
      plan_progress: {
        total: 3,
        done: 1,
        skipped: 0,
        failed: 0,
        pending: 1,
        extra: 0,
        percent: 67,
        steps: [
          { order: 1, description: '提取例会决议与行动项', status: 'done', evidence_step_order: 2 },
          { order: 2, description: '核查竞品最新定价', status: 'done', evidence_step_order: 4 },
          { order: 3, description: '生成周报 Word 初稿', status: 'pending', evidence_step_order: null },
        ],
      },
      steps: [
        { step_order: 1, step_type: 'search', tool_used: 'file_read', status: 'done', duration_ms: 640, description: '读取例会纪要转写稿 meeting_1223.txt', input_params: { path: 'meeting_1223.txt' }, output_result: '提取 6 项决议、4 位负责人、3 个关键时间节点' },
        { step_order: 2, step_type: 'action', tool_used: 'web_search', status: 'done', duration_ms: 3120, description: '检索竞品 Pro 版官方定价页', input_params: { query: 'Pro pricing plans 2026' }, output_result: '已核对 5 家官网：其中 2 家近期调整套餐权益' },
        { step_order: 3, step_type: 'subaction', tool_used: 'agent_delegate', status: 'running', duration_ms: 18400, description: '委派「市场情报员」深挖调价影响', input_params: { agent: '市场情报员' }, output_result: '子任务 #1025 执行中：已完成 3/5 家对比' },
        { step_order: 4, step_type: 'running', tool_used: 'office_docx_write', status: 'running', duration_ms: 0, description: '生成《第 52 周产品周报》Word 初稿', input_params: { file_name: '第52周产品周报.docx' }, output_result: null },
      ],
    },
  }),
  1030: taskDetail({
    ...TASK_LIST[2],
    input_text: '下周要发 Q1 新品，帮我把渠道策略、发布会文案和风险预案一起准备出来。',
    input_type: 'voice',
    overrides: {
      plan_steps: [
        { order: 1, description: '分析近 30 天渠道转化基准并给出预算配比', tool: 'web_search' },
        { order: 2, description: '撰写发布会核心卖点文案与媒体通稿', tool: 'file_write' },
        { order: 3, description: '梳理交付与舆情风险，形成应急预案', tool: 'file_write' },
      ],
      plan_progress: {
        total: 3, done: 0, skipped: 0, failed: 0, pending: 2, extra: 1, percent: 33,
        steps: [
          { order: 1, description: '渠道投放基准分析', status: 'pending', evidence_step_order: null },
          { order: 2, description: '发布会文案撰写', status: 'pending', evidence_step_order: null },
          { order: 3, description: '风险预案整理', status: 'done', evidence_step_order: 3 },
        ],
      },
      steps: [
        { step_order: 1, step_type: 'subaction', tool_used: 'agent_spawn', status: 'done', duration_ms: 820, description: '创建子任务并分派给「市场情报员」', input_params: { role: '市场情报员' }, output_result: '子任务 #1031 已启动' },
        { step_order: 2, step_type: 'subaction', tool_used: 'agent_spawn', status: 'done', duration_ms: 790, description: '创建子任务并分派给「文档与简报」', input_params: { role: '文档与简报' }, output_result: '子任务 #1032 已启动' },
        { step_order: 3, step_type: 'action', tool_used: 'file_write', status: 'done', duration_ms: 1420, description: '汇总风险预案清单', input_params: { path: '风险预案_v1.md' }, output_result: '已写入 8 项风险与应对措施' },
      ],
    },
  }),
  1020: taskDetail({
    ...TASK_LIST[5],
    input_text: '帮我看看竞品这次调价对我们续约客户的影响。',
    workspace_path: 'D:\\Work\\market-insight',
    result_summary: '已完成 5 家竞品套餐对比：竞品 A 下调 Pro 月费 15% 但取消并发额度赠送；预计对我方 12 家中小客户影响有限，建议主打「并发不限量 + 本地化交付」差异点。',
    steps: [
      { step_order: 1, step_type: 'search', tool_used: 'web_search', status: 'done', duration_ms: 4120, description: '抓取竞品定价页', input_params: { sites: 5 }, output_result: '5/5 官网价格抓取成功' },
      { step_order: 2, step_type: 'finish', tool_used: 'office_xlsx_write', status: 'done', duration_ms: 2280, description: '生成竞品价格对比表', input_params: { file_name: '竞品价格对比_1223.xlsx' }, output_result: '已写入 outputs 并登记来源' },
    ],
  }),
}

export const MESSAGES = {
  'sess-weekly': [
    {
      id: 5001,
      task_id: 1019,
      session_id: 'sess-weekly',
      role: 'user',
      content: '下午例会 3 点的录音转写在 meeting_1223.txt，帮我把行动项整理出来。',
      created_at: minsAgo(26),
      metadata: null,
    },
    {
      id: 5002,
      task_id: 1019,
      session_id: 'sess-weekly',
      role: 'assistant',
      content:
        '已整理出 **6 项决议、4 位负责人**，最关键的 3 个节点是：\n\n- **12月25日**：新品落地页冻结文案与设计终稿（负责人：陈默）\n- **12月27日**：渠道投放素材全部过审（负责人：周宁）\n- **12月30日**：灰度客户开放白名单（负责人：产品组）\n\n需要我顺着这些节点继续推进吗？',
      created_at: minsAgo(25),
      metadata: null,
    },
    {
      id: 5003,
      task_id: 1024,
      session_id: 'sess-weekly',
      role: 'user',
      content: '整理本周例会复盘，顺手对比一下竞品 Pro 版最新价格，五点前给我一份周报。',
      created_at: minsAgo(3),
      metadata: { input_type: 'voice' },
    },
    {
      id: 5004,
      task_id: 1024,
      session_id: 'sess-weekly',
      role: 'assistant',
      content:
        '收到，我正在统筹处理：\n\n1. **例会复盘**：决议与行动项已归档进周报「本周进展」章节；\n2. **竞品价格**：已派「市场情报员」核查 5 家官网，目前完成 3 家，发现竞品 A 的 Pro 版下调月费 15%；\n3. **周报产出**：《第52周产品周报.docx》初稿正在生成，完成后放入产出目录，并在「需要我」里提醒你验收。',
      created_at: minsAgo(2),
      metadata: null,
    },
  ],
  'sess-team': [
    {
      id: 6001,
      task_id: 1030,
      session_id: 'sess-team',
      role: 'user',
      content: '下周要发 Q1 新品，帮我把渠道策略、发布会文案和风险预案一起准备出来。',
      created_at: minsAgo(5),
      metadata: { input_type: 'voice' },
    },
    {
      id: 6002,
      task_id: 1030,
      session_id: 'sess-team',
      role: 'assistant',
      content:
        '已为你组建临时协作小组，**3 条线并行推进**：\n\n- **渠道策略** → 市场情报员（正在汇总近 30 天渠道转化基准）\n- **发布会文案与通稿** → 文档与简报（已产出核心卖点初稿）\n- **风险预案** → 项目统筹（已写入 `风险预案_v1.md`，共 8 项应对）\n\n我会持续跟踪各线进度，遇到需要你拍板的预算或排期会集中到「需要我」。',
      created_at: minsAgo(4),
      metadata: null,
    },
  ],
  'sess-pricing': [
    {
      id: 6101,
      task_id: 1020,
      session_id: 'sess-pricing',
      role: 'user',
      content: '帮我看看竞品这次调价对我们续约客户的影响。',
      created_at: minsAgo(45),
      metadata: null,
    },
    {
      id: 6102,
      task_id: 1020,
      session_id: 'sess-pricing',
      role: 'assistant',
      content:
        '对比已完成，结论如下：\n\n- 竞品 A Pro 月费降 **15%**，但取消了并发额度赠送，重度团队实际成本反而上升约 **8%**；\n- 其余 4 家维持原价，仅调整年付折扣。\n\n**建议**：续约沟通主打「并发不限量 + 本地文件交付」，不跟随降价。完整明细已生成 `竞品价格对比_1223.xlsx`。',
      created_at: minsAgo(35),
      metadata: null,
    },
  ],
}

export const AUTONOMY_OVERVIEW = {
  active_goals: 3,
  paused_goals: 0,
  pending_proposals: 2,
  pending_inbox: 3,
  pending_outbox: 1,
  failed_outbox: 0,
  dead_outbox: 0,
  autonomy_paused: false,
  autonomy_level: 'L2',
  budget_json: { daily_token_limit: 500000, used_tokens: 124000 },
  dnd_json: { enabled: true, start: '22:30', end: '08:30', allow_high_priority: true },
  next_action_at: '2026-12-24T09:30:00+08:00',
}

export const AUTONOMY_GOALS = {
  items: [
    {
      id: 301,
      agent_id: 2,
      title: '持续跟踪 5 家核心竞品定价与功能更新',
      objective: '每天上午自动核查竞品官网定价页与更新日志，发现实质性变化时生成影响分析并推送建议。',
      success_criteria: '重大定价变动 2 小时内产出对比简报；零漏报',
      status: 'active',
      priority: 1,
      autonomy_level: 'L2',
      budget_json: { daily_tasks: 3 },
      next_action_at: '2026-12-24T09:30:00+08:00',
      expires_at: null,
      current_task_id: null,
      version: 4,
      created_at: '2026-12-10T09:00:00+08:00',
      updated_at: minsAgo(18),
    },
    {
      id: 302,
      agent_id: 1,
      title: '每周五 17:00 前交付团队周报初稿',
      objective: '汇总本周例会行动项完成情况与关键指标，按既定模板生成周报并提交验收。',
      success_criteria: '17:00 前准时提交；行动项覆盖率 100%',
      status: 'active',
      priority: 2,
      autonomy_level: 'L2',
      budget_json: { weekly_tasks: 1 },
      next_action_at: '2026-12-25T16:30:00+08:00',
      expires_at: null,
      current_task_id: 1024,
      version: 2,
      created_at: '2026-12-01T09:00:00+08:00',
      updated_at: minsAgo(60),
    },
    {
      id: 303,
      agent_id: 2,
      title: 'Q1 新品上市渠道情报储备',
      objective: '收集目标行业近 30 天投放渠道基准与头部案例，为上市预算分配提供依据。',
      success_criteria: '覆盖 4 个主要渠道，给出可执行预算配比建议',
      status: 'active',
      priority: 2,
      autonomy_level: 'L1',
      budget_json: { weekly_tasks: 2 },
      next_action_at: '2026-12-24T14:00:00+08:00',
      expires_at: null,
      current_task_id: null,
      version: 1,
      created_at: '2026-12-18T09:00:00+08:00',
      updated_at: minsAgo(90),
    },
  ],
  next_cursor: null,
}

export const AUTONOMY_INBOX = {
  items: [
    {
      id: 7001,
      goal_id: 301,
      event_type: 'proposal',
      source: 'autonomy',
      source_id: 'proposal-pricing-a',
      payload_json: {
        summary: '竞品 A Pro 版降价 15%：建议更新销售话术页并通知 12 家临近续约客户',
        risk: 'medium',
        reason: '检测到竞品 A 官网 Pro 月费由 ¥199 调整为 ¥169（降幅 15%），12 家存量客户将在 30 天内到期。',
        expected_output: '更新销售应对话术文档，并起草 12 封客户续约沟通邮件（草稿待审，不自动发送）。',
        estimated_minutes: 8,
      },
      status: 'pending',
      attempts: 1,
      last_error: null,
      created_at: minsAgo(14),
      updated_at: minsAgo(14),
      processed_at: null,
    },
    {
      id: 7002,
      goal_id: 302,
      event_type: 'proposal',
      source: 'autonomy',
      source_id: 'proposal-schedule-adjust',
      payload_json: {
        summary: '将「竞品周报核查」从周五下午提前到周四 17:00，避开例会高峰期',
        risk: 'low',
        reason: '过去 4 周周五 16:00–18:00 任务排队时长平均增加 11 分钟，提前 1 天可稳定准时交付。',
        expected_output: '仅调整定时执行时间，不改变交付模板与接收人。',
        estimated_minutes: 1,
      },
      status: 'pending',
      attempts: 1,
      last_error: null,
      created_at: minsAgo(48),
      updated_at: minsAgo(48),
      processed_at: null,
    },
    {
      id: 7003,
      goal_id: 303,
      event_type: 'proposal',
      source: 'autonomy',
      source_id: 'proposal-channel-note',
      payload_json: {
        summary: '渠道基准报告已生成，建议追加 2 个垂直行业媒体渠道进入观察清单',
        risk: 'low',
        reason: '垂直媒体近 30 天阅读转化率高于行业均值 22%。',
        expected_output: '在情报观察清单中新增 2 个 RSS 源，每日自动追踪。',
        estimated_minutes: 3,
      },
      status: 'pending',
      attempts: 1,
      last_error: null,
      created_at: minsAgo(85),
      updated_at: minsAgo(85),
      processed_at: null,
    },
  ],
  next_cursor: null,
}

export const AUTONOMY_OUTBOX = {
  items: [
    { id: 8001, channel: 'inbox', priority: 'high', title: '竞品 A Pro 版调价提醒', body: 'Pro 月费下调 15%，续约影响分析已就绪，等待你确认是否更新销售话术。', status: 'sent', next_attempt_at: null, related_task_id: 1020, expires_at: null, attempts: 1, last_error: null, sent_at: minsAgo(14), created_at: minsAgo(14), updated_at: minsAgo(14) },
    { id: 8002, channel: 'ws', priority: 'normal', title: '本周工作简报已生成', body: '第 51 周团队工作简报（含 3 份 Word 交付物）已归档到产出目录。', status: 'sent', next_attempt_at: null, related_task_id: 1012, expires_at: null, attempts: 1, last_error: null, sent_at: '2026-12-20T17:00:00+08:00', created_at: '2026-12-20T17:00:00+08:00', updated_at: '2026-12-20T17:00:00+08:00' },
  ],
  next_cursor: null,
}

export const AUTONOMY_POLICY = {
  id: 1,
  scope_type: 'user',
  scope_id: null,
  autonomy_level: 'L2',
  allowed_tools_json: { allow: ['web_search', 'file_read', 'file_write', 'office_docx_write'] },
  budget_json: { daily_token_limit: 500000, max_concurrent_goals: 4 },
  dnd_json: { enabled: true, start: '22:30', end: '08:30', allow_high_priority: true },
  enabled: true,
  version: 3,
  created_at: '2026-12-01T09:00:00+08:00',
  updated_at: minsAgo(300),
}

export const SCHEDULES = [
  { id: 11, name: '每日竞品与行业动态晨报', agent_id: 2, input_text: '汇总过去 24 小时 5 家核心竞品更新与行业政策变化，生成一页晨报并放到工作台。', command_mode: 'action', workspace_path: 'D:\\Work\\market-insight', schedule_kind: 'daily', schedule_hour: 9, schedule_minute: 30, schedule_weekday: null, interval_minutes: null, enabled: true, next_run_at: '2026-12-24T09:30:00+08:00', last_run_at: '2026-12-23T09:30:00+08:00', run_count: 24, last_status: 'succeeded', created_at: '2026-11-28T09:00:00+08:00', updated_at: '2026-12-23T09:30:00+08:00' },
  { id: 12, name: '每周五团队周报初稿', agent_id: 1, input_text: '汇总本周任务执行结果与例会行动项完成情况，生成《团队周报》Word 初稿并提醒我验收。', command_mode: 'action', workspace_path: 'D:\\Work\\q1-launch', schedule_kind: 'weekly', schedule_hour: 16, schedule_minute: 45, schedule_weekday: 5, interval_minutes: null, enabled: true, next_run_at: '2026-12-25T16:45:00+08:00', last_run_at: '2026-12-18T16:45:00+08:00', run_count: 5, last_status: 'succeeded', created_at: '2026-11-20T09:00:00+08:00', updated_at: '2026-12-18T16:45:00+08:00' },
  { id: 13, name: '回款与项目里程碑风险巡检', agent_id: 4, input_text: '检查项目台账中 14 天内到期的里程碑与未回款条目，列出风险清单并通知负责人。', command_mode: 'action', workspace_path: 'D:\\Work\\q1-launch', schedule_kind: 'weekly', schedule_hour: 10, schedule_minute: 0, schedule_weekday: 1, interval_minutes: null, enabled: true, next_run_at: '2026-12-28T10:00:00+08:00', last_run_at: '2026-12-21T10:00:00+08:00', run_count: 4, last_status: 'succeeded', created_at: '2026-11-25T09:00:00+08:00', updated_at: '2026-12-21T10:00:00+08:00' },
  { id: 14, name: '桌面下载目录每周整理归档', agent_id: 4, input_text: '将桌面下载文件夹中的 PDF、表格与安装包按项目归类，清理 30 天前的临时压缩包。', command_mode: 'action', workspace_path: 'D:\\Work\\q1-launch', schedule_kind: 'weekly', schedule_hour: 18, schedule_minute: 30, schedule_weekday: 5, interval_minutes: null, enabled: false, next_run_at: null, last_run_at: '2026-12-18T18:30:00+08:00', run_count: 3, last_status: 'succeeded', created_at: '2026-11-25T09:00:00+08:00', updated_at: '2026-12-20T12:00:00+08:00' },
]

export const MEMORIES_GLOBAL = [
  { id: 501, category: 'preference', content: '周报控制在 1 页以内，先写结论与风险，再列细节，不要套话。', source: 'explicit', review_status: 'approved', utility_score: 0.92, use_count: 14, verified: true, confidence: 'high', created_at: '2026-12-05T10:00:00+08:00' },
  { id: 502, category: 'habit', content: '每天上午 9:30 看昨日的竞品与行业动态简报，周末不推送非紧急消息。', source: 'inferred', review_status: 'approved', utility_score: 0.88, use_count: 21, verified: true, confidence: 'high', created_at: '2026-12-08T09:32:00+08:00' },
  { id: 503, category: 'personal_info', content: '我负责产品增长线，周报汇报对象是产品 VP；常用汇报格式为 Word + 一页数据表。', source: 'explicit', review_status: 'approved', utility_score: 0.9, use_count: 9, verified: true, confidence: 'high', created_at: '2026-12-02T14:20:00+08:00' },
  { id: 504, category: 'special_memory', content: '客户「星河科技」对交付时间敏感：任何可能影响里程碑的延期风险，优先级设为最高并立即提醒。', source: 'explicit', review_status: 'approved', utility_score: 0.95, use_count: 6, verified: true, confidence: 'high', created_at: '2026-12-14T11:15:00+08:00' },
  { id: 505, category: 'preference', content: '对外邮件语气专业克制，先给结论和行动建议；涉及报价调整必须先让我确认再发送。', source: 'inferred', review_status: 'approved', utility_score: 0.86, use_count: 11, verified: true, confidence: 'medium', created_at: '2026-12-12T16:40:00+08:00' },
  { id: 506, category: 'habit', content: '竞品价格对比默认关注 5 家核心对手（竞品 A/B/C/D/E），重点看 Pro 档月费与并发额度。', source: 'inferred', review_status: 'approved', utility_score: 0.84, use_count: 8, verified: true, confidence: 'medium', created_at: '2026-12-15T15:10:00+08:00' },
]

export const MEMORIES_PENDING = [
  { id: 507, category: 'preference', content: '是否将「渠道转化率周报」的接收范围扩大到市场部 3 位负责人？', source: 'inferred', review_status: 'pending', utility_score: 0.5, use_count: 1, verified: false, confidence: 'low', created_at: minsAgo(42) },
]

export const LEARNING_METRICS = {
  window: '7d',
  since: '2026-12-16T00:00:00+08:00',
  generated_at: NOW,
  total_tasks: 68,
  completed_tasks: 64,
  completion_rate: 0.941,
  rework_rate: 0.06,
  intervention_rate: 0.08,
  fake_completion_count: 0,
  memory_feedback_count: 32,
  memory_recall_useful_rate: 0.89,
  memory_contradiction_rate: 0.03,
  skill_draft_total: 4,
  skill_draft_approved: 3,
  skill_draft_adoption_rate: 0.75,
  total_tokens: 842000,
  reflection_tokens: 41000,
  reflection_cost_ratio: 0.049,
}

export const LEARNING_TRENDS = {
  days: 30,
  since: '2026-11-23T00:00:00+08:00',
  generated_at: NOW,
  degraded: false,
  degrade_reason: null,
  degraded_at: null,
  points: Array.from({ length: 14 }, (_, i) => ({
    date: `2026-12-${String(10 + i).padStart(2, '0')}`,
    total_tasks: 6 + (i % 5),
    completed_tasks: 5 + (i % 5),
    completion_rate: 0.88 + (i % 4) * 0.02,
    rework_rate: 0.05,
    intervention_rate: 0.08,
    feedback_total: 2,
    memory_recall_useful_rate: 0.82 + i * 0.005,
    memory_contradiction_rate: 0.03,
  })),
}

export const REPORTS = [
  {
    id: 9001,
    workspace_id: 1,
    agent_id: 1,
    task_id: 1020,
    status: 'done',
    summary: '已完成 5 家核心竞品 Pro 套餐价格与权益对比，识别出竞品 A 降价 15% 但削减并发额度的关键变化，给出 12 家临近续约客户的差异化沟通建议。',
    deliverables: [
      { type: 'excel', name: '竞品价格对比_1223.xlsx', path: 'D:\\Work\\market-insight\\竞品价格对比_1223.xlsx', size_bytes: 38400, source_tool: 'office_xlsx_write' },
      { type: 'md', name: '续约客户沟通建议.md', path: 'D:\\Work\\market-insight\\续约客户沟通建议.md', size_bytes: 6200, source_tool: 'file_write' },
    ],
    conclusions: [{ text: '竞品 A 重度团队实际成本反升 8%，建议主打并发不限量差异点' }],
    evidence: [
      { tool: 'web_search', ok: true, elapsed_ms: 4120, args: { sites: 5 }, result: '5/5 官网价格抓取成功' },
      { tool: 'office_xlsx_write', ok: true, elapsed_ms: 2280, args: {}, result: '已写入产出目录' },
    ],
    open_issues: [],
    blockers: null,
    follow_ups: '等待确认是否将竞品 A 对比结论同步至销售话术库。',
    info_updated_at: minsAgo(35),
    created_at: minsAgo(35),
    updated_at: minsAgo(35),
  },
  {
    id: 9002,
    workspace_id: 1,
    agent_id: 4,
    task_id: 1018,
    status: 'done',
    summary: '已将下载目录中的 46 个文件按「新品发布 / 合同票据 / 安装包」归档完毕，清理 12 个过期临时压缩包，释放 1.8 GB 磁盘空间。',
    deliverables: [{ type: 'csv', name: '桌面归档清单_1223.csv', path: 'D:\\Work\\q1-launch\\桌面归档清单_1223.csv', size_bytes: 8200, source_tool: 'file_write' }],
    conclusions: null,
    evidence: [
      { tool: 'file_move', ok: true, elapsed_ms: 1820, args: { count: 46 }, result: '46 个文件归档成功，零覆盖冲突' },
      { tool: 'file_delete_temp', ok: true, elapsed_ms: 640, args: { count: 12 }, result: '释放 1.8 GB' },
    ],
    open_issues: [],
    blockers: null,
    follow_ups: null,
    info_updated_at: minsAgo(184),
    created_at: minsAgo(184),
    updated_at: minsAgo(184),
  },
  {
    id: 9003,
    workspace_id: 1,
    agent_id: 1,
    task_id: 1012,
    status: 'done',
    summary: '第 51 周团队工作简报已汇总 21 项已完成任务与 3 项里程碑延期预警，按你的偏好压缩为一页结论 + 数据附表。',
    deliverables: [
      { type: 'word', name: '第51周团队工作简报.docx', path: 'D:\\Work\\q1-launch\\第51周团队工作简报.docx', size_bytes: 52200, source_tool: 'office_docx_write' },
    ],
    conclusions: [{ text: '整体按期率 91%，需关注设计终稿资源排期' }],
    evidence: [{ tool: 'office_docx_write', ok: true, elapsed_ms: 2940, args: {}, result: 'Word 写入并校验成功' }],
    open_issues: [{ text: '落地页视觉终稿依赖外部设计排期，存在 1 天缓冲风险' }],
    blockers: null,
    follow_ups: '建议周三前确认设计外包档期。',
    info_updated_at: '2026-12-20T17:00:00+08:00',
    created_at: '2026-12-20T17:00:00+08:00',
    updated_at: '2026-12-20T17:00:00+08:00',
  },
]

export const OUTPUTS = [
  { id: 4001, agent_id: 2, task_id: 1020, file_name: '竞品价格对比_1223.xlsx', file_type: 'excel', file_path: 'D:\\Work\\market-insight\\竞品价格对比_1223.xlsx', file_size: 38400, run_id: 'run-8f3a91c2b4', step_order: 2, source_tool: 'office_xlsx_write', tags: ['竞品分析', '周报素材'], is_deleted: false, created_at: minsAgo(35) },
  { id: 4002, agent_id: 1, task_id: 1012, file_name: '第51周团队工作简报.docx', file_type: 'word', file_path: 'D:\\Work\\q1-launch\\第51周团队工作简报.docx', file_size: 52200, run_id: 'run-4b7e12d90a', step_order: 4, source_tool: 'office_docx_write', tags: ['周报'], is_deleted: false, created_at: '2026-12-20T17:00:00+08:00' },
  { id: 4003, agent_id: 1, task_id: 1030, file_name: '风险预案_v1.md', file_path: 'D:\\Work\\q1-launch\\风险预案_v1.md', file_type: 'md', file_size: 9200, run_id: 'run-91ac45e2f8', step_order: 3, source_tool: 'file_write', tags: ['Q1发布', '风控'], is_deleted: false, created_at: minsAgo(3) },
  { id: 4004, agent_id: 3, task_id: 1022, file_name: '新品核心卖点文案_定稿.docx', file_type: 'word', file_path: 'D:\\Work\\q1-launch\\新品核心卖点文案_定稿.docx', file_size: 28600, run_id: 'run-3d5f70a1c9', step_order: 3, source_tool: 'office_docx_write', tags: ['Q1发布', '文案'], is_deleted: false, created_at: minsAgo(240) },
]

export const NOTIFICATIONS = [
  { id: 3001, type: 'waiting_input', agent_id: 2, title: '竞品 A 调价提案等你确认', content: '建议更新销售应对话术并通知 12 家临近续约客户，是否批准执行？', task_id: 1020, is_read: false, read_at: null, created_at: minsAgo(14) },
  { id: 3002, type: 'task_done', agent_id: 4, title: '桌面文件归档已完成', content: '46 个文件已按项目归档，释放 1.8 GB 空间，点击查看归档清单。', task_id: 1018, is_read: false, read_at: null, created_at: minsAgo(184) },
  { id: 3003, type: 'task_done', agent_id: 1, title: '第 51 周团队工作简报已交付', content: 'Word 简报与一页附表已生成，点击前往验收。', task_id: 1012, is_read: true, read_at: '2026-12-20T17:30:00+08:00', created_at: '2026-12-20T17:00:00+08:00' },
]

export const SKILLS = [
  { id: 1, skill_code: 'weekly-report', name: '结构化周报生成', description: '按结论优先模板汇总任务与例会纪要，自动生成交付 Word。', trigger_text: '写周报', is_active: true },
  { id: 2, skill_code: 'competitor-watch', name: '竞品定价巡检', description: '定时抓取竞品官网价格与套餐权益并做差异对比。', trigger_text: '竞品对比', is_active: true },
  { id: 3, skill_code: 'meeting-minutes', name: '会议录音转纪要', description: '从会议转写文本中提炼决议、负责人与截止时间。', trigger_text: '整理纪要', is_active: true },
]

export const TOOLS = [
  { id: 1, tool_code: 'web_search', name: '联网检索', description: '搜索公开网页与官网信息', risk_level: 'low', phase: 'P1', is_active: true },
  { id: 2, tool_code: 'file_read', name: '文件读取', description: '读取工作区文件内容', risk_level: 'low', phase: 'P1', is_active: true },
  { id: 3, tool_code: 'file_write', name: '文件写入', description: '在工作区创建或更新文件', risk_level: 'medium', phase: 'P1', is_active: true },
  { id: 4, tool_code: 'office_docx_write', name: '生成 Word', description: '生成带样式的 Word 文档', risk_level: 'low', phase: 'P1', is_active: true },
  { id: 5, tool_code: 'office_xlsx_write', name: '生成 Excel', description: '生成结构化 Excel 表格', risk_level: 'low', phase: 'P1', is_active: true },
]

function pageOf(records, query = {}) {
  const page = Number(query.page || 1)
  const size = Number(query.size || 20)
  return { records, total: records.length, page, size, pages: 1, has_more: false }
}

/** 语音唤醒演示状态（由 capture-ui.mjs 在适当时机打开开关） */
export const wakeMock = {
  // 队列里待前端认领的指令；前端 claim 后移入 ackedItems
  pendingItems: [],
  claimedIds: new Set(),
  ackedIds: new Set(),
  // 收音遥测：stage = 'passive_listening' | 'wake_confirmed' | 'command_capture'
  captureStage: 'passive_listening',
  captureActive: false,
  capturePartial: '',
  captureRemainingS: 9.6,
  captureElapsedS: 2.4,
}

function buildWakeHealth() {
  const now = Date.now() / 1000
  return {
    enabled: true,
    state: 'listening',
    daemon: {
      state: 'listening',
      state_label: wakeMock.captureActive ? '收音中 · 正在聆听你的指令' : '监听中 · 说出「你好沃博特」即可唤醒',
      stage: wakeMock.captureStage,
      wake_mode: 'asr_fallback',
      require_vad: true,
      pid: 28416,
    },
    presence: { listening: true, visible: true, voice_page_open: true, user_id: 1 },
    queue_pending: wakeMock.pendingItems.length,
    config: {
      wake_mode: 'asr_fallback',
      require_vad: true,
      keywords: ['你好沃博特', '嘿沃博特'],
      keywords_score: 1.5,
      keywords_threshold: 0.25,
      utterance_max_s: 12,
      utterance_silence_s: 1.6,
      cooldown_s: 2.5,
    },
    metrics: {
      kws_detected: 18,
      asr_fallback_used: 18,
      vad_started: 64,
      echo_filtered: 0,
      utterance_truncated: 0,
      false_wake: 0,
      wake_latency_p50_ms: 410,
      wake_latency_p95_ms: 780,
    },
    capture: wakeMock.captureActive
      ? {
          active: true,
          stage: wakeMock.captureStage,
          started_at: now - wakeMock.captureElapsedS,
          elapsed_s: wakeMock.captureElapsedS,
          max_s: 12,
          remaining_s: wakeMock.captureRemainingS,
          silence_s: 1.2,
          silence_remaining_s: null,
          partial_text: wakeMock.capturePartial,
          in_speech: true,
          server_now: now,
        }
      : { active: false, stage: 'passive_listening' },
  }
}

/** 构造 Playwright route handler */
export function installApiMocks(page, { onUnmatched } = {}) {
  // 只拦截路径以 /api/ 开头的请求，绝不误伤 Vite 的 /src/api/*.ts 模块脚本
  return page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const q = Object.fromEntries(url.searchParams.entries())
    const method = req.method().toUpperCase()
    const origin = req.headers()['origin'] || 'http://localhost:5175'
    const corsHeaders = {
      'Access-Control-Allow-Origin': origin,
      'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Allow-Methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
      'Access-Control-Allow-Headers':
        req.headers()['access-control-request-headers'] ||
        'Content-Type,X-Requested-With,X-CSRF-Token,Authorization,X-Verbot-CSRF',
    }
    if (method === 'OPTIONS') {
      return route.fulfill({ status: 204, headers: corsHeaders, body: '' })
    }
    const ok = (data) =>
      route.fulfill({
        status: 200,
        headers: { 'Content-Type': 'application/json', ...corsHeaders },
        body: JSON.stringify({ code: 200, message: 'ok', data }),
      })
    const bodyJson = () => {
      try { return req.postDataJSON() || {} } catch { return {} }
    }

    // 认证与会话
    if (path === '/api/v1/users/profile') return ok(PROFILE)
    if (path === '/api/v1/users/settings') {
      return ok({
        user_id: 1,
        theme: 'dark',
        tts_enabled: true,
        tts_volume: 0.8,
        tts_voice: 'longxiaochun',
        default_permission: 'workspace_write',
        default_model_id: 1,
        desktop_notifications: true,
        updated_at: NOW,
      })
    }
    if (path === '/api/v1/auth/refresh') return ok({ expires_in: 7200 })
    if (path === '/api/v1/auth/login') return ok({ token: 'mock-token', user: PROFILE, expires_in: 7200 })
    if (path === '/api/v1/ws-ticket' || path === '/api/v1/voice-ticket') {
      return ok({ ticket: 'mock-ws-ticket', expires_in: 60, scope: 'agent_status' })
    }

    // 项目 / 会话 / 消息
    if (path === '/api/v1/projects') return ok(PROJECTS)
    if (path === '/api/v1/sessions' && method === 'GET') return ok(pageOf(SESSIONS, q))
    const sessMsgMatch = path.match(/^\/api\/v1\/sessions\/([^/]+)\/messages$/)
    if (sessMsgMatch) {
      const sid = decodeURIComponent(sessMsgMatch[1])
      if (method === 'GET') {
        return ok({ items: MESSAGES[sid] || [], has_more: false, next_before_id: null })
      }
      if (method === 'POST') {
        const body = req.postDataJSON() || {}
        const content = body.content || body.text || ''
        const arr = (MESSAGES[sid] ||= [])
        arr.push({ id: 9000 + arr.length, task_id: 1035, session_id: sid, role: 'user', content, created_at: new Date().toISOString(), metadata: null })
        return ok({ task_id: 1035, session_id: sid, status: 'running', action: 'created', created_at: new Date().toISOString() })
      }
    }

    // 任务 / 子任务 / 计划 / 事件
    const taskMatch = path.match(/^\/api\/v1\/tasks\/(\d+)(\/.*)?$/)
    if (taskMatch) {
      const id = Number(taskMatch[1])
      const sub = taskMatch[2] || ''
      if (sub === '/permissions') return ok([])
      if (sub === '/events') return ok({ items: [], events: [], next_cursor: null, has_more: false })
      if (sub === '/changes') return ok({ checkpoints: [], files: [], summary: {} })
      if (sub === '/agent-runs') return ok([])
      if (sub === '/team-plan') return ok(null)
      if (!sub && method === 'GET') {
        const t = TASK_DETAILS[id]
        if (t) return ok(t)
        return ok(taskDetail({ ...TASK_LIST.find((x) => x.id === id) || TASK_LIST[0], id }))
      }
      if (method === 'POST' && sub === '/execute') return ok({ task_id: id, status: 'running' })
    }
    if (path === '/api/v1/tasks' && method === 'GET') return ok(pageOf(TASK_LIST, q))
    if (path === '/api/v1/tasks' && method === 'POST') {
      const body = req.postDataJSON() || {}
      const id = 1040
      TASK_LIST.unshift({ ...TASK_LIST[0], id, title: body.title || body.input_text || '新任务', status: 'running', stage: 'working/queued', last_task_status: 'running' })
      return ok({ task_id: id, session_id: body.session_id || `sess-${Date.now()}`, status: 'running', stage: 'working/queued', created_at: new Date().toISOString() })
    }
    if (path === '/api/v1/tasks/decompose') return ok({ subtasks: [] })

    // Agents / 模型 / 工具 / 技能
    if (path === '/api/v1/agents/status') return ok(AGENTS_STATUS)
    if (path === '/api/v1/agents' && method === 'GET') return ok(pageOf(AGENTS, q))
    const agentMatch = path.match(/^\/api\/v1\/agents\/(\d+)$/)
    if (agentMatch) return ok(AGENT_DETAILS[Number(agentMatch[1])] || AGENT_DETAILS[1])
    if (path === '/api/v1/models') return ok(MODELS)
    if (path === '/api/v1/tools') return ok(TOOLS)
    if (path === '/api/v1/skills') return ok(SKILLS)
    if (path === '/api/v1/skill-drafts') return ok([])
    if (path === '/api/v1/team-templates') return ok(pageOf([], q))
    if (path === '/api/v1/mcp/servers') return ok([])
    if (path === '/api/v1/mcp/presets') return ok([])

    // 自主中心
    if (path === '/api/v1/autonomy/overview') return ok(AUTONOMY_OVERVIEW)
    if (path === '/api/v1/autonomy/goals' && method === 'GET') return ok(AUTONOMY_GOALS)
    if (path === '/api/v1/autonomy/inbox' && method === 'GET') return ok(AUTONOMY_INBOX)
    if (path === '/api/v1/autonomy/outbox' && method === 'GET') return ok(AUTONOMY_OUTBOX)
    if (path === '/api/v1/autonomy/policies' && method === 'GET') return ok(AUTONOMY_POLICY)
    const inboxDecision = path.match(/^\/api\/v1\/autonomy\/inbox\/(\d+)\/decision$/)
    if (inboxDecision && method === 'POST') {
      const id = Number(inboxDecision[1])
      const body = req.postDataJSON() || {}
      const target = AUTONOMY_INBOX.items.find((it) => it.id === id)
      if (target) {
        target.status = body.decision === 'approve' ? 'done' : body.decision === 'reject' ? 'dropped' : 'pending'
        AUTONOMY_OVERVIEW.pending_proposals = Math.max(0, AUTONOMY_OVERVIEW.pending_proposals - 1)
        AUTONOMY_OVERVIEW.pending_inbox = Math.max(0, AUTONOMY_OVERVIEW.pending_inbox - 1)
        return ok({ ...target, processed_at: new Date().toISOString() })
      }
    }

    // 定时任务 / 简报 / 产出 / 记忆 / 通知 / 学习指标 / 用量
    if (path === '/api/v1/schedules' && method === 'GET') return ok(SCHEDULES)
    if (path === '/api/v1/reports' && method === 'GET') return ok(pageOf(REPORTS, q))
    if (path === '/api/v1/outputs' && method === 'GET') return ok(pageOf(OUTPUTS, q))
    const outputContent = path.match(/^\/api\/v1\/outputs\/(\d+)\/content$/)
    if (outputContent) {
      const o = OUTPUTS.find((x) => x.id === Number(outputContent[1])) || OUTPUTS[2]
      return ok({
        id: o.id,
        file_name: o.file_name,
        file_type: o.file_type,
        content: '# 风险预案 v1\n\n1. 渠道审核延迟：预留 48 小时备选投放渠道……\n2. 核心卖点同质化：强化本地文件闭环与长期记忆差异……',
        size_bytes: o.file_size || 9000,
        truncated: false,
        source: 'snapshot',
      })
    }
    const outputMatch = path.match(/^\/api\/v1\/outputs\/(\d+)$/)
    if (outputMatch) {
      const o = OUTPUTS.find((x) => x.id === Number(outputMatch[1])) || OUTPUTS[0]
      return ok({ ...o, user_id: 1, cloud_url: null, is_cloud_synced: false, updated_at: o.created_at })
    }
    if (path === '/api/v1/memories/global/pending') return ok(pageOf(MEMORIES_PENDING, q))
    if (path === '/api/v1/memories/global/short-term') {
      return ok({
        items: [
          { entry_id: 'st-1', content: '本轮会话：竞品 A Pro 降价 15%，周报与续约话术正在联动更新。', at: minsAgo(2) },
          { entry_id: 'st-2', content: '用户偏好确认：周报先结论后细节，不超过 1 页。', at: minsAgo(8) },
        ],
        total: 2,
        ttl_seconds: 3500,
      })
    }
    if (path === '/api/v1/memories/global') return ok(pageOf(MEMORIES_GLOBAL, q))
    if (path === '/api/v1/memories/semantic-search') {
      return ok({ query: q.query || '', scope: 'global', items: MEMORIES_GLOBAL.slice(0, 3).map((m, i) => ({ id: m.id, agent_id: null, category: m.category, content: m.content, source: m.source, created_at: m.created_at, distance: 0.12 + i * 0.07 })) })
    }
    if (/^\/api\/v1\/agents\/\d+\/memories\/short-term$/.test(path)) return ok({ items: [], total: 0, ttl_seconds: 3600 })
    if (/^\/api\/v1\/agents\/\d+\/memories$/.test(path)) {
      return ok(pageOf([{ id: 601, agent_id: 2, category: 'preference', content: '优先对比 Pro 档官方月付价，不使用第三方代购报价。', source: 'explicit', expiry_type: 'permanent', utility_score: 0.9, use_count: 7, verified: true, confidence: 'high', created_at: minsAgo(600) }], q))
    }
    if (path === '/api/v1/learning/metrics') return ok(LEARNING_METRICS)
    if (path === '/api/v1/learning/metrics/trends') return ok(LEARNING_TRENDS)
    if (path === '/api/v1/notifications/unread-count') return ok({ count: 2 })
    if (path === '/api/v1/notifications' && method === 'GET') return ok(pageOf(NOTIFICATIONS, q))
    if (path === '/api/v1/usage/summary') return ok({ total_tokens: 124000, task_count: 68, by_agent: [], by_day: [] })
    if (path === '/api/v1/files/workspace/list') return ok({ items: [], files: [], root: '' })

    // 语音唤醒相关接口：voiceClient 是裸 axios（不拆 {code,message,data}），直接返回原始 JSON
    if (path.startsWith('/api/v1/voice/wake/')) {
      const raw = (data, status = 200) =>
        route.fulfill({
          status,
          headers: { 'Content-Type': 'application/json', ...corsHeaders },
          body: JSON.stringify(data),
        })
      if (path === '/api/v1/voice/wake/last') return raw(null)
      if (path === '/api/v1/voice/wake/pending') {
        const items = wakeMock.pendingItems
          .filter((it) => !wakeMock.claimedIds.has(it.request_id) && !wakeMock.ackedIds.has(it.request_id))
          .map((it) => ({ ...it, state: 'pending' }))
        return raw({ items, server_time: Date.now() / 1000 })
      }
      if (path === '/api/v1/voice/wake/claim' && method === 'POST') {
        const body = bodyJson()
        const rid = body.request_id || ''
        const exists = wakeMock.pendingItems.some((it) => it.request_id === rid)
        if (!exists || wakeMock.claimedIds.has(rid) || wakeMock.ackedIds.has(rid)) {
          return raw({ claimed: false, state: 'claimed', task_id: null })
        }
        wakeMock.claimedIds.add(rid)
        return raw({ claimed: true, state: 'claimed', task_id: null })
      }
      if (path === '/api/v1/voice/wake/ack' && method === 'POST') {
        const body = bodyJson()
        if (body.request_id) wakeMock.ackedIds.add(body.request_id)
        return raw({ ok: true, state: body.state || (body.task_id ? 'executed' : 'prefilled') })
      }
      if (path === '/api/v1/voice/wake/presence' || path === '/api/v1/voice/wake/tts-playing') return raw({ ok: true })
      if (path === '/api/v1/voice/wake/health') return raw(buildWakeHealth())
    }

    // 其余未显式匹配的接口：兼容 records / items 两种分页结构，绝不让页面报错
    if (method === 'GET') {
      if (onUnmatched) onUnmatched(`${method} ${path}`)
      return ok({ records: [], items: [], total: 0, page: 1, size: 20, next_cursor: null, has_more: false })
    }
    onUnmatched && onUnmatched(`${method} ${path} (non-GET)`)
    return ok({ ok: true })
  })
}
