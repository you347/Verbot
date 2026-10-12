// Verbot Mock 数据 —— 对齐《需求文档》《agent配置数据模型》P0 语义
// 接入后端后以 /api 返回数据替换

// ---- 智能体（agent 配置数据模型） ----
export const agents = [
  {
    id: 'ag-deepseek',
    name: 'DeepSeek',
    avatar: 'DS',
    role: '资料检索 · 文档处理',
    model: 'deepseek-chat',
    status: 'running',
    apiKeyMasked: 'sk-****e7f',
    skills: ['file_search', 'file_read', 'code_exec'],
    memoryEnabled: true,
    currentTask: { title: '整理桌面PDF并按日期归档', progress: 78, step: '步骤 3/4', avgTime: '平均耗时 2.4min' },
    stats: { tasks: 127, successRate: 94, avgMinutes: 2.8, outputs: 36 }
  },
  {
    id: 'ag-claude',
    name: 'Claude',
    avatar: 'CL',
    role: '数据分析 · 报告撰写',
    model: 'claude-sonnet',
    status: 'waiting_input',
    apiKeyMasked: 'sk-****m2c',
    skills: ['web_search', 'file_read', 'code_exec', 'file_write'],
    memoryEnabled: true,
    currentTask: { title: '分析销售数据生成周报', waiting: '请选择图表方案 A / B' },
    stats: { tasks: 58, successRate: 96, avgMinutes: 4.1, outputs: 22 }
  },
  {
    id: 'ag-browser',
    name: 'Browser',
    avatar: 'BR',
    role: '网页搜索 · 内容抓取',
    model: 'gpt-4o-mini',
    status: 'done',
    apiKeyMasked: 'sk-****e7f',
    skills: ['web_search', 'web_fetch'],
    memoryEnabled: false,
    currentTask: { title: '检索 2025 宏观经济数据', done: '产出 2 个文件 · 成功率 96%' },
    stats: { tasks: 84, successRate: 91, avgMinutes: 1.6, outputs: 47 }
  },
  {
    id: 'ag-writer',
    name: 'Writer',
    avatar: 'WR',
    role: '文案起草 · 文档润色',
    model: 'deepseek-chat',
    status: 'idle',
    apiKeyMasked: 'sk-****m2c',
    skills: ['file_read', 'file_write'],
    memoryEnabled: true,
    currentTask: { title: '起草产品发布文案', idle: '已停止 · 历史记录保留' },
    stats: { tasks: 31, successRate: 97, avgMinutes: 3.2, outputs: 15 }
  }
]

// ---- 内置 Skill ----
export const builtinSkills = [
  { name: 'file_search', desc: '搜索指定路径下的文件' },
  { name: 'file_read', desc: '读取 PDF/Word/Excel/TXT' },
  { name: 'web_search', desc: '网页搜索信息' },
  { name: 'code_exec', desc: '沙箱隔离执行 Python 代码' },
  { name: 'file_write', desc: '在工作区内写入文件' },
  { name: 'web_fetch', desc: '抓取网页正文内容' }
]

// ---- 会话列表（侧边栏） ----
export const conversations = [
  { id: 'cv-1', title: '整理桌面PDF并按日期归档', status: 'executing', time: '刚刚' },
  { id: 'cv-2', title: '分析销售数据生成周报', status: 'done', time: '1 小时前' },
  { id: 'cv-3', title: '检索 2025 宏观经济数据', status: 'done', time: '昨天' },
  { id: 'cv-4', title: '起草产品发布文案', status: 'waiting_input', time: '昨天' }
]

// ---- 后台任务 ----
export const backgroundTasks = [
  { id: 'bt-1', title: '文件归档', status: 'executing', progress: 72 },
  { id: 'bt-2', title: '依赖安装', status: 'done' }
]

// ---- 当前任务（工作台主区） ----
export const activeTask = {
  id: 'T-1042',
  title: '整理桌面PDF并按日期归档',
  agentId: 'ag-deepseek',
  skills: ['file_search', 'code_exec'],
  workspace: 'Desktop',
  mode: 'goal', // plan 规划优先 | goal 自主完成
  messages: [
    {
      id: 'm-1',
      role: 'user',
      time: '09:21',
      text: '帮我整理桌面上的 PDF 文件，按日期分类归档到对应文件夹。'
    },
    {
      id: 'm-2',
      role: 'agent',
      agentName: 'DeepSeek',
      time: '09:21',
      text: '已扫描 Desktop 工作区，找到 23 个 PDF。执行计划如下：\n1. 按文件修改日期分组（2024 / 2025 / 2026）\n2. 在工作区内创建「按年份归档」目录结构\n3. 移动文件并生成归档清单 manifest.json\n请确认后我开始执行。'
    },
    {
      id: 'm-3',
      role: 'tool',
      tool: 'move_files',
      title: '执行步骤 3/4 · 移动文件至 2025/ 目录',
      status: 'executing',
      elapsed: '12s',
      lines: [
        { type: 'cmd', text: '$ move Desktop/年报Q4.pdf → 归档/2025/' },
        { type: 'ok', text: 'SandboxGuard：路径校验通过 · 白名单内读写' },
        { type: 'info', text: '进度 18/23 · 跳过 1 个加密文件' }
      ],
      progress: 78
    }
  ]
}

// ---- 任务追踪（右侧栏，并发 3 个） ----
export const trackedTasks = [
  { id: 'T-1042', agent: 'DeepSeek', title: 'PDF 归档', status: 'running', progress: 78 },
  { id: 'T-1039', agent: 'Claude', title: '周报分析', status: 'waiting_input' },
  { id: 'T-1036', agent: 'Browser', title: '经济数据检索', status: 'done' }
]

// ---- 四象限记忆 ----
export const memoryQuadrants = [
  { key: 'global_long', name: '全局长期', desc: '共享 · 手动管理', count: 12 },
  { key: 'private_long', name: '私有长期', desc: '经验沉淀', count: 34 },
  { key: 'private_short', name: '私有短期', desc: '会话上下文', count: 8 },
  { key: 'global_short', name: '全局短期', desc: '跨 Agent 广播', count: 3 }
]

export const memoryEntries = [
  { id: 'mem-1', quadrant: 'global_long', content: '用户偏好：归档目录按「年份/季度」两级组织', updatedAt: '2026-10-08' },
  { id: 'mem-2', quadrant: 'global_long', content: '工作区白名单：Desktop、Documents，禁止访问 C:\\', updatedAt: '2026-10-05' },
  { id: 'mem-3', quadrant: 'private_long', agent: 'DeepSeek', content: 'PDF 归档时跳过加密文件并记录到 manifest', updatedAt: '2026-10-11' },
  { id: 'mem-4', quadrant: 'private_long', agent: 'Claude', content: '周报图表优先使用折线图展示趋势', updatedAt: '2026-10-10' },
  { id: 'mem-5', quadrant: 'private_short', agent: 'DeepSeek', content: '当前任务：2025 目录已移动 18/23 个文件', updatedAt: '刚刚' },
  { id: 'mem-6', quadrant: 'global_short', content: 'Claude 需要人工输入：图表方案 A/B 选择', updatedAt: '2 分钟前' }
]

// ---- 消息中心（顶部下拉面板） ----
export const notifications = [
  { id: 'n-1', type: 'waiting_input', agent: 'Claude', text: '周报分析等待输入：请选择图表方案 A / B', time: '2 分钟前', unread: true },
  { id: 'n-2', type: 'done', agent: 'Browser', text: '经济数据检索已完成，产出 2 个文件', time: '1 小时前', unread: true },
  { id: 'n-3', type: 'error', agent: 'DeepSeek', text: '跳过 1 个加密文件：年报_加密.pdf', time: '3 小时前', unread: false },
  { id: 'n-4', type: 'system', agent: '桌面终端', text: 'ESP32 终端已连接（MQTT · 在线）', time: '今天 08:30', unread: true }
]

// ---- 产出文件 ----
export const outputs = [
  { id: 'o-1', name: 'manifest.json', task: '整理桌面PDF并按日期归档', agent: 'DeepSeek', size: '4.2 KB', time: '10 分钟前', type: 'json' },
  { id: 'o-2', name: '2025宏观经济数据.csv', task: '检索 2025 宏观经济数据', agent: 'Browser', size: '128 KB', time: '1 小时前', type: 'csv' },
  { id: 'o-3', name: '检索摘要.md', task: '检索 2025 宏观经济数据', agent: 'Browser', size: '6.8 KB', time: '1 小时前', type: 'md' },
  { id: 'o-4', name: '产品发布文案_v2.docx', task: '起草产品发布文案', agent: 'Writer', size: '32 KB', time: '昨天', type: 'docx' }
]

// ---- ESP32 桌面终端 ----
export const terminal = {
  name: '桌面终端',
  status: 'online', // online | offline
  protocol: 'MQTT',
  screen: { device: 'Verbot Dashboard', size: '320×240' },
  agents: [
    { name: 'DeepSeek', status: 'running', extra: '78%' },
    { name: 'Claude', status: 'waiting_input' },
    { name: 'Browser', status: 'done', extra: 'OK' }
  ],
  lastEvent: 'Claude needs your input',
  voice: '“你好 Verbot” 唤醒语音监听 · 边缘TTS播报开启'
}

// ---- Agent 模板（创建页） ----
export const agentTemplates = [
  { id: 'tpl-research', name: '检索助手', role: '资料检索 · 文档处理', skills: ['file_search', 'file_read', 'web_search'] },
  { id: 'tpl-analyst', name: '数据分析', role: '数据分析 · 报告撰写', skills: ['file_read', 'code_exec', 'file_write'] },
  { id: 'tpl-browser', name: '网页助手', role: '网页搜索 · 内容抓取', skills: ['web_search', 'web_fetch'] },
  { id: 'tpl-writer', name: '文案助手', role: '文案起草 · 文档润色', skills: ['file_read', 'file_write'] }
]

// ---- 快捷键（P0 仅支持 Windows） ----
export const shortcuts = [
  { keys: ['Ctrl', 'L'], desc: '聚焦输入框 / 新建任务' },
  { keys: ['Ctrl', 'K'], desc: '打开命令面板' },
  { keys: ['Ctrl', '.'], desc: '中断当前执行中的任务' }
]
