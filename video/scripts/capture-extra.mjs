/**
 * 补拍 2 组真实前端素材（不改前端源码）：
 * 1) 工作台打开右侧生态洞察栏（InsightsZone：Kwey 派发 + DayMind 今日日程）+ 完成摘要卡；
 * 2) 语音页全屏正在收音状态（含激活态唤醒收音卡片的目标框）。
 */
import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {
  installApiMocks,
  wakeMock,
  TASK_LIST,
  TASK_DETAILS,
  MESSAGES,
  SESSIONS,
} from './ui-mocks.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const outDir = path.join(root, 'public', 'ui');
const BASE = process.env.VERBOT_UI_URL || 'http://localhost:5175';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const DPR = 2;

const todayStr = new Date().toISOString().slice(0, 10);
const fridayStr = (() => {
  const d = new Date();
  d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7 || 7));
  return d.toISOString().slice(0, 10);
})();
const minsAgo = (m) => new Date(Date.now() - m * 60000).toISOString();
const EXPENSE_USER_TEXT = '把桌面这周的报销单整理成表格，周五下班前提醒我交周报。';

if (!SESSIONS.some((s) => s.session_id === 'sess-expense')) {
  SESSIONS.push({
    session_id: 'sess-expense', title: '12月报销汇总与周报提醒', agent_id: 1, project_id: 1,
    workspace_path: 'D:\\Work\\finance-desk', status: 'active', pinned: true, last_task_id: 1051,
    last_task_status: 'done', task_count: 1, message_count: 2, last_message_at: minsAgo(2),
    created_at: minsAgo(10), updated_at: minsAgo(1),
  });
}
if (!TASK_LIST.some((t) => t.id === 1051)) {
  TASK_LIST.unshift({
    id: 1051, agent_id: 1, session_id: 'sess-expense', title: '整理 12 月报销单并建周报提醒',
    status: 'done', stage: 'ended', command_mode: 'action', input_type: 'voice', pinned: true,
    created_at: minsAgo(3), updated_at: minsAgo(0.5), started_at: minsAgo(3), completed_at: minsAgo(0.3),
  });
}
TASK_LIST.find((t) => t.id === 1051).status = 'done';
TASK_LIST.find((t) => t.id === 1051).stage = 'ended';
TASK_DETAILS[1051] = {
  ...TASK_LIST.find((t) => t.id === 1051),
  workspace_path: 'D:\\Work\\finance-desk', attachments: [], error_message: null, retry_count: 0,
  token_budget: null, tokens_used: 12480, budget_exceeded: false, input_text: EXPENSE_USER_TEXT,
  input_type: 'voice',
  plan_steps: [
    {order: 1, description: '检索报销票据', tool: 'file_search'},
    {order: 2, description: '核对票据金额', tool: 'office_read'},
    {order: 3, description: '生成汇总表', tool: 'code_exec'},
    {order: 4, description: '建周报提醒', tool: 'daymind_create_task'},
  ],
  plan_hash: '7c9e2b41d08f3a6b5e12', plan_version: 1, permission_mode: 'workspace_write',
  status: 'done', stage: 'ended', completed_at: minsAgo(0.3), duration_ms: 26500,
  result_summary: '已核对 24 笔报销共 ¥18,640.00（差旅 ¥12,480 / 招待 ¥6,160），生成 Excel 汇总明细与 Word 说明；DayMind 已建好周五 17:30 提醒，说明文档已同步到 Kwey 知识库。',
  plan_progress: {total: 4, done: 4, skipped: 0, failed: 0, pending: 0, extra: 0, percent: 100, steps: [
    {order: 1, description: '检索报销票据', status: 'done', evidence_step_order: 1},
    {order: 2, description: '核对票据金额', status: 'done', evidence_step_order: 2},
    {order: 3, description: '生成汇总表', status: 'done', evidence_step_order: 3},
    {order: 4, description: '建周报提醒', status: 'done', evidence_step_order: 4},
  ]},
  steps: [
    {step_order: 1, step_type: 'search', tool_used: 'file_search', status: 'done', duration_ms: 860, description: '检索桌面报销票据（24 张）', input_params: {}, output_result: '24 个文件'},
    {step_order: 2, step_type: 'action', tool_used: 'office_read', status: 'done', duration_ms: 2410, description: '读取并核对票据金额', input_params: {}, output_result: '合计 ¥18,640.00'},
    {step_order: 3, step_type: 'action', tool_used: 'code_exec', status: 'done', duration_ms: 4100, description: '沙箱汇总生成 Excel 与 Word', input_params: {language: 'python'}, output_result: '生成 2 个产出文件'},
    {step_order: 4, step_type: 'finish', tool_used: 'daymind_create_task', status: 'done', duration_ms: 520, description: '创建 DayMind 周五 17:30 提醒', input_params: {title: '提交 12 月报销汇总与周报'}, output_result: `已创建 ${fridayStr} 17:30 日程`},
  ],
};
MESSAGES['sess-expense'] = [
  {id: 6101, task_id: 1051, session_id: 'sess-expense', role: 'user', content: EXPENSE_USER_TEXT, created_at: minsAgo(3), metadata: {input_type: 'voice'}},
  {id: 6102, task_id: 1051, session_id: 'sess-expense', role: 'assistant', content: '已经做好了：**24 笔报销共 ¥18,640.00**（差旅 ¥12,480、招待 ¥6,160），Excel 明细表和 Word 说明都在产出目录里；周五 17:30 的提交提醒已建进 DayMind。', created_at: minsAgo(2.8), metadata: null},
];
const EXPENSE_OUTPUTS = [
  {id: 9101, task_id: 1051, user_id: 1, file_name: '12月报销汇总.xlsx', file_path: '/output/12月报销汇总.xlsx', file_type: 'xlsx', file_size: 28416, created_at: minsAgo(0.5)},
  {id: 9102, task_id: 1051, user_id: 1, file_name: '12月报销汇总说明.docx', file_path: '/output/12月报销汇总说明.docx', file_type: 'docx', file_size: 41280, created_at: minsAgo(0.4)},
];

function initScript() {
  localStorage.setItem('verbot_profile', JSON.stringify({user_id: 1, id: 1, username: 'linxiao', nickname: '林晓', email: 'linxiao@verbot.ai', role: 'admin', expires_in: 7200}));
  localStorage.setItem('verbot-theme', 'dark');
  localStorage.setItem('verbot.onboarding.v1', JSON.stringify({completed: true, default_permission: 'workspace_write', model_id: 1, project_id: 1}));
  localStorage.setItem('verbot_voice_wake_listen', '1');
  localStorage.setItem('verbot.insights.open', '1');
  localStorage.setItem('verbot.sidebar.collapsed', '0');
}

async function makePage(browser) {
  const context = await browser.newContext({viewport: {width: 1920, height: 1080}, deviceScaleFactor: DPR});
  await context.addInitScript(initScript);
  const page = await context.newPage();
  await installApiMocks(page);
  await page.route('**/api/v1/integrations/**', async (route) => {
    const u = new URL(route.request().url());
    const p = u.pathname;
    const cors = {'Access-Control-Allow-Origin': 'http://localhost:5175', 'Access-Control-Allow-Credentials': 'true'};
    const ok = (data) => route.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({code: 200, message: 'ok', data})});
    if (p === '/api/v1/integrations/status') {
      return ok({python: {configured: true, reachable: true, detail: '已连接'}, kwey: {configured: true, reachable: true, detail: '已连接'}, daymind: {configured: true, reachable: true, detail: '已连接'}, checked_at: new Date().toISOString()});
    }
    if (p === '/api/v1/integrations/daymind/tasks') {
      return ok({configured: true, tasks: [
        {id: 'dm-1', title: '晨间阅读 30 分钟（习惯打卡）', date: todayStr, time: '09:00', completed: true},
        {id: 'dm-2', title: '部门月度复盘会', date: todayStr, time: '16:00', completed: false},
        {id: 'dm-3', title: '提交 12 月报销汇总与周报', date: todayStr, time: '17:30', completed: false},
      ]});
    }
    if (p === '/api/v1/integrations/dispatches') {
      return ok([
        {id: 31, task_id: 1051, target: 'kwey', title: '12月报销汇总说明.md（已归档）', status: 'completed', external_ref: 'note-8821', created_at: minsAgo(0.4)},
        {id: 32, task_id: 1051, target: 'daymind', title: '周五 17:30 提交报销周报', status: 'completed', external_ref: 'dm-3', created_at: minsAgo(0.4)},
      ]);
    }
    return route.fallback();
  });
  await page.route('**/api/v1/outputs**', (route) => {
    const cors = {'Access-Control-Allow-Origin': 'http://localhost:5175', 'Access-Control-Allow-Credentials': 'true'};
    route.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({code: 200, message: 'ok', data: {records: EXPENSE_OUTPUTS, items: EXPENSE_OUTPUTS, total: 2, page: 1, size: 50}})});
  });
  const state = {wakeActive: false};
  await page.route('**/api/v1/voice/wake/health**', (route) => {
    const now = Date.now() / 1000;
    const active = state.wakeActive;
    const cors = {'Access-Control-Allow-Origin': 'http://localhost:5175', 'Access-Control-Allow-Credentials': 'true'};
    route.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({
      enabled: true, state: 'listening', stage: active ? 'command_capture' : 'passive_listening',
      daemon: {state: 'listening', stage: active ? 'command_capture' : 'passive_listening', wake_mode: 'local_kws', require_vad: true},
      presence: {listening: true, voice_page_open: true, visible: true},
      queue_pending: 0,
      config: {wake_mode: 'local_kws', require_vad: true, keywords: ['你好沃博特'], utterance_max_s: 12, utterance_silence_s: 0.9},
      metrics: {},
      capture: active ? {active: true, stage: 'command_capture', started_at: now - 4.6, elapsed_s: 4.6, max_s: 12, remaining_s: 7.4, silence_s: 0, silence_remaining_s: 0.9, partial_text: EXPENSE_USER_TEXT, in_speech: true, server_now: now} : undefined,
    })});
  });
  return {context, page, state};
}

const manifest = {shots: {}};
const browser = await chromium.launch({executablePath: CHROME, headless: true, args: ['--disable-gpu', '--no-sandbox']});

try {
  // 1) 工作台 + 右侧生态洞察栏 + 完成摘要卡
  {
    const {context, page} = await makePage(browser);
    await page.goto(`${BASE}/dashboard?task=1051`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(4200);
    await page.mouse.wheel(0, 1400);
    await page.waitForTimeout(1200);
    const hasAside = await page.evaluate(() => {
      const as = [...document.querySelectorAll('aside')].filter((a) => (a.innerText || '').includes('今日日程'));
      return as.map((a) => ({w: a.getBoundingClientRect().width, h: a.getBoundingClientRect().height, text: (a.innerText || '').slice(0, 120)}));
    });
    console.log('  aside info:', JSON.stringify(hasAside));
    const asideLoc = page.locator('aside').filter({hasText: '今日日程'}).last();
    if (await asideLoc.count()) {
      const box = await asideLoc.boundingBox();
      await asideLoc.screenshot({path: path.join(outDir, 'v3-insights-rail.png'), animations: 'allow'});
      const relFor = async (selectorOrText, isText = false) => page.evaluate(({sel, isText, origin, w, h}) => {
        let el;
        if (isText) {
          const all = [...document.querySelectorAll('li, section, div')].filter((n) => (n.innerText || '').includes(sel));
          all.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
          el = all[0];
        } else el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {x: (r.left - origin.x) / w, y: (r.top - origin.y) / h, w: r.width / w, h: r.height / h, label: (el.innerText || '').slice(0, 40)};
      }, {sel: selectorOrText, isText, origin: {x: box.x, y: box.y}, w: box.width, h: box.height});
      manifest.shots['v3-insights-rail'] = {
        file: 'ui/v3-insights-rail.png',
        imageWidth: Math.round(box.width * DPR),
        imageHeight: Math.round(box.height * DPR),
        transparent: false,
        targets: {
          daymindSection: await page.evaluate(({origin, w, h}) => {
            const secs = [...document.querySelectorAll('aside section')].filter((n) => (n.innerText || '').includes('今日日程'));
            secs.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
            if (!secs[0]) return null;
            const r = secs[0].getBoundingClientRect();
            return {x: (r.left - origin.x) / w, y: (r.top - origin.y) / h, w: r.width / w, h: r.height / h, label: (secs[0].innerText || '').slice(0, 60)};
          }, {origin: {x: box.x, y: box.y}, w: box.width, h: box.height}),
          taskRow: await relFor('提交 12 月报销汇总与周报', true),
          dispatchArea: await page.evaluate(({origin, w, h}) => {
            const as = [...document.querySelectorAll('aside')].filter((a) => (a.innerText || '').includes('今日日程'));
            const scope = as[0] || document;
            const els = [...scope.querySelectorAll('li, div')].filter((n) => (n.innerText || '').includes('12月报销汇总说明.md'));
            els.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
            if (!els[0]) return null;
            const r = els[0].getBoundingClientRect();
            return {x: (r.left - origin.x) / w, y: (r.top - origin.y) / h, w: r.width / w, h: r.height / h, label: (els[0].innerText || '').slice(0, 40)};
          }, {origin: {x: box.x, y: box.y}, w: box.width, h: box.height}),
        },
      };
      console.log('  ✓ v3-insights-rail:', manifest.shots['v3-insights-rail'].imageWidth, 'x', manifest.shots['v3-insights-rail'].imageHeight, JSON.stringify(manifest.shots['v3-insights-rail'].targets));
    }
    // 全页截图（含完成摘要与右栏）
    await page.screenshot({path: path.join(outDir, 'v3-workbench-ecosystem-full.png'), animations: 'allow'});
    const fullTargets = await page.evaluate(() => {
      const res = {};
      const c = document.querySelector('[aria-label="任务完成摘要"]');
      if (c) {const r = c.getBoundingClientRect(); res.completionCard = {x: r.left / innerWidth, y: r.top / innerHeight, w: r.width / innerWidth, h: r.height / innerHeight};}
      const as = [...document.querySelectorAll('aside')].filter((a) => (a.innerText || '').includes('今日日程'));
      if (as[0]) {const r = as[0].getBoundingClientRect(); res.rail = {x: r.left / innerWidth, y: r.top / innerHeight, w: r.width / innerWidth, h: r.height / innerHeight};}
      return res;
    });
    manifest.shots['v3-workbench-ecosystem-full'] = {file: 'ui/v3-workbench-ecosystem-full.png', imageWidth: 3840, imageHeight: 2160, transparent: false, targets: fullTargets};
    console.log('  ✓ v3-workbench-ecosystem-full targets:', JSON.stringify(fullTargets));
    await context.close();
  }

  // 2) 语音页全屏收音中
  {
    const {context, page, state} = await makePage(browser);
    state.wakeActive = true;
    wakeMock.captureActive = true;
    wakeMock.captureStage = 'command_capture';
    wakeMock.capturePartial = EXPENSE_USER_TEXT;
    wakeMock.captureElapsedS = 4.6;
    wakeMock.captureRemainingS = 7.4;
    await page.goto(`${BASE}/settings/voice`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(3600);
    await page.waitForSelector('.voice-wake-capture--active', {state: 'visible', timeout: 8000});
    await page.waitForTimeout(500);
    await page.screenshot({path: path.join(outDir, 'v3-voice-full.png'), animations: 'allow'});
    const targets = await page.evaluate(() => {
      const r = document.querySelector('.voice-wake-capture').getBoundingClientRect();
      const panel = document.querySelector('.voice__panel').getBoundingClientRect();
      return {
        captureCard: {x: r.left / innerWidth, y: r.top / innerHeight, w: r.width / innerWidth, h: r.height / innerHeight},
        panel: {x: panel.left / innerWidth, y: panel.top / innerHeight, w: panel.width / innerWidth, h: panel.height / innerHeight},
      };
    });
    manifest.shots['v3-voice-full'] = {file: 'ui/v3-voice-full.png', imageWidth: 3840, imageHeight: 2160, transparent: false, targets};
    console.log('  ✓ v3-voice-full:', JSON.stringify(targets));
    await context.close();
  }
} finally {
  await browser.close();
  fs.writeFileSync(path.join(root, 'src', 'ui-v3-extra-manifest.json'), JSON.stringify(manifest, null, 2));
}
