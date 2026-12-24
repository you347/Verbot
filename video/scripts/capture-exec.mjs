import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {installApiMocks, TASK_LIST, TASK_DETAILS, MESSAGES, SESSIONS} from './ui-mocks.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const outDir = path.join(root, 'public', 'ui');
const BASE = 'http://localhost:5175';
const DPR = 2;
const minsAgo = (m) => new Date(Date.now() - m * 60000).toISOString();
const EXPENSE_USER_TEXT = '把桌面这周的报销单整理成表格，周五下班前提醒我交周报。';
const fridayStr = (() => {const d = new Date(); d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7 || 7)); return d.toISOString().slice(0, 10);})();

if (!SESSIONS.some((s) => s.session_id === 'sess-expense')) {
  SESSIONS.push({session_id: 'sess-expense', title: '12月报销汇总与周报提醒', agent_id: 1, project_id: 1, workspace_path: 'D:\\Work\\finance-desk', status: 'active', pinned: true, last_task_id: 1051, last_task_status: 'running', task_count: 1, message_count: 2, last_message_at: minsAgo(1), created_at: minsAgo(10), updated_at: minsAgo(0.5)});
}
const item = {id: 1051, agent_id: 1, session_id: 'sess-expense', title: '整理 12 月报销单并建周报提醒', status: 'running', stage: 'working', command_mode: 'action', input_type: 'voice', pinned: true, created_at: minsAgo(3), updated_at: minsAgo(0.1), started_at: minsAgo(3), completed_at: null};
const idx = TASK_LIST.findIndex((t) => t.id === 1051);
if (idx >= 0) TASK_LIST[idx] = item; else TASK_LIST.unshift(item);

const steps = [
  {id: 501, step_order: 1, step_type: 'search', tool_used: 'file_search', status: 'done', duration_ms: 860, description: '在桌面「报销单_12月」检索本月 PDF 发票与报销明细', input_params: {pattern: '报销单_12月/*', recursive: true}, output_result: '找到 24 个票据文件（PDF 发票 18 张、行程单图片 6 张）', created_at: minsAgo(2.6)},
  {id: 502, step_order: 2, step_type: 'action', tool_used: 'office_read', status: 'done', duration_ms: 2410, description: '读取票据金额、日期与报销事由并交叉核对', input_params: {path: '/workspace/报销单_12月/'}, output_result: '已核对 24 笔：合计 ¥18,640.00（差旅 ¥12,480 / 招待 ¥6,160），无重复票据', created_at: minsAgo(2.2)},
  {id: 503, step_order: 3, step_type: 'action', tool_used: 'code_exec', status: 'running', duration_ms: 3200, description: '在沙箱内汇总生成《12月报销汇总.xlsx》与 Word 说明', input_params: {language: 'python', sandbox_level: 'L2'}, output_result: null, created_at: minsAgo(1.4)},
  {id: 504, step_order: 4, step_type: 'action', tool_used: 'daymind_create_task', status: 'pending', duration_ms: 0, description: '在 DayMind 创建「周五 17:30 提交周报」日程提醒', input_params: {title: '提交 12 月报销汇总与周报', date: fridayStr, time: '17:30'}, output_result: null, created_at: minsAgo(1.3)},
];
TASK_DETAILS[1051] = {
  ...item, workspace_path: 'D:\\Work\\finance-desk', attachments: [], error_message: null, retry_count: 0,
  token_budget: null, tokens_used: 8420, budget_exceeded: false, input_text: EXPENSE_USER_TEXT, input_type: 'voice',
  plan_steps: steps.map((s) => ({order: s.step_order, description: s.description, tool: s.tool_used})),
  plan_hash: '7c9e2b41d08f3a6b5e12', plan_version: 1, permission_mode: 'workspace_write', result_summary: null,
  steps,
};
MESSAGES['sess-expense'] = [
  {id: 6101, task_id: 1051, session_id: 'sess-expense', role: 'user', content: EXPENSE_USER_TEXT, created_at: minsAgo(3), metadata: {input_type: 'voice'}},
  {id: 6102, task_id: 1051, session_id: 'sess-expense', role: 'assistant', content: '已找齐桌面 24 张票据并核对完毕：**合计 ¥18,640.00**（差旅 ¥12,480、招待 ¥6,160，无重复票据）。正在沙箱里生成 Excel 汇总明细表和 Word 说明，随后帮你建好周五 17:30 的提醒。', created_at: minsAgo(1.4), metadata: null},
];

const browser = await chromium.launch({executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true, args: ['--disable-gpu', '--no-sandbox']});
const context = await browser.newContext({viewport: {width: 1920, height: 1080}, deviceScaleFactor: DPR});
await context.addInitScript(() => {
  localStorage.setItem('verbot_profile', JSON.stringify({user_id: 1, id: 1, username: 'linxiao', nickname: '林晓', role: 'admin'}));
  localStorage.setItem('verbot-theme', 'dark');
  localStorage.setItem('verbot.onboarding.v1', JSON.stringify({completed: true, default_permission: 'workspace_write'}));
  localStorage.setItem('verbot.insights.open', '0');
});
const page = await context.newPage();
await installApiMocks(page);
await page.route('**/api/v1/integrations/**', (r) => {
  const req = r.request();
  const cors = {'Access-Control-Allow-Origin': 'http://localhost:5175', 'Access-Control-Allow-Credentials': 'true', 'Access-Control-Allow-Headers': req.headers()['access-control-request-headers'] || 'Content-Type,Authorization,X-Verbot-CSRF'};
  if (req.method() === 'OPTIONS') return r.fulfill({status: 204, headers: cors, body: ''});
  return r.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({code: 200, message: 'ok', data: {python: {configured: true, reachable: true, detail: '已连接'}, kwey: {configured: true, reachable: true, detail: '已连接'}, daymind: {configured: true, reachable: true, detail: '已连接'}, tasks: []}})});
});

try {
  await page.goto(`${BASE}/dashboard?task=1051`, {waitUntil: 'domcontentloaded'});
  await page.waitForTimeout(4200);
  const treeCount = await page.locator('.tree').count();
  console.log('  .tree count:', treeCount);
  // 展开 L1 树与 L2 阶段折叠，露出全部工具步骤与真实输出
  await page.evaluate(() => {
    const root = document.querySelector('.tree');
    if (!root) return;
    root.querySelectorAll('button, [role="button"]').forEach((b) => {
      const expanded = b.getAttribute('aria-expanded');
      if (expanded === 'false') (b).click();
      else if (b.classList.contains('tree__toggle') || b.classList.contains('tree__chevron')) (b).click();
    });
  });
  await page.waitForTimeout(800);
  await page.evaluate(() => {
    const root = document.querySelector('.tree');
    if (root) root.scrollIntoView({block: 'center'});
  });
  await page.waitForTimeout(800);
  const treeText = (await page.locator('.tree').first().innerText().catch(() => '')).slice(0, 400);
  console.log('  tree text:', treeText.replace(/\n/g, ' | '));

  await page.screenshot({path: path.join(outDir, 'v3-execution-full.png'), animations: 'allow'});
  const fullTargets = await page.evaluate(() => {
    const t = document.querySelector('.tree');
    const r = t ? t.getBoundingClientRect() : null;
    return r ? {tree: {x: r.left / innerWidth, y: r.top / innerHeight, w: r.width / innerWidth, h: r.height / innerHeight}} : {};
  });
  const manifest = {shots: {'v3-execution-full': {file: 'ui/v3-execution-full.png', imageWidth: 3840, imageHeight: 2160, transparent: false, targets: fullTargets}}};

  if (treeCount > 0) {
    // 若全页里树被内部滚动裁掉，直接元素截图（Playwright 会自动滚动到元素）
    const treeLoc = page.locator('.tree').first();
    await treeLoc.scrollIntoViewIfNeeded();
    await page.waitForTimeout(500);
    const tb = await treeLoc.boundingBox();
    await treeLoc.screenshot({path: path.join(outDir, 'v3-exec-tree-card.png'), animations: 'allow'});
    const stepsBoxes = await page.locator('.tree').first().evaluate((rootEl) => {
      const items = [...rootEl.querySelectorAll('[class*="item"], [class*="step"], [class*="node"]')].filter((el) => {
        const t = el.innerText || '';
        return t.includes('报销单_12月') || t.includes('18,640') || t.includes('汇总生成');
      });
      items.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
      return items.slice(0, 3).map((el) => {
        const r = el.getBoundingClientRect();
        return {x: r.left, y: r.top, w: r.width, h: r.height, label: (el.innerText || '').slice(0, 30)};
      });
    });
    const origin = {x: tb.x, y: tb.y};
    const rel = (b) => b && {x: (b.x - origin.x) / tb.width, y: (b.y - origin.y) / tb.height, w: b.w / tb.width, h: b.h / tb.height, label: b.label};
    const stepTargets = {};
    stepsBoxes.forEach((b, i) => {stepTargets[`row${i + 1}`] = rel(b);});
    manifest.shots['v3-exec-tree-card'] = {
      file: 'ui/v3-exec-tree-card.png', imageWidth: Math.round(tb.width * DPR), imageHeight: Math.round(tb.height * DPR), transparent: false, targets: {steps: stepTargets},
    };
    console.log('  ✓ v3-exec-tree-card:', manifest.shots['v3-exec-tree-card'].imageWidth, 'x', manifest.shots['v3-exec-tree-card'].imageHeight, 'rows:', stepsBoxes.length);
  }
  fs.writeFileSync(path.join(root, 'src', 'ui-v3-exec-manifest.json'), JSON.stringify(manifest, null, 2));
} finally {
  await browser.close();
}
