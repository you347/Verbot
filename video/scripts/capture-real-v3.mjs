/**
 * v3 真实业务场景截图（不改前端源码）：
 * 主线 = Verbot 真实工具链（file_search / office_read / code_exec / office_xlsx_write /
 * daymind_create_task / kwey 派发）+ 计划确认 + 工具审批 + 本地语音唤醒收音 + 桌宠气泡交付。
 * 额外注入：真实 FakeWebSocket 支持 window.__pushWs()，走通 ws/client.ts -> Pinia store -> 真实组件。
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
fs.mkdirSync(outDir, {recursive: true});

const BASE = process.env.VERBOT_UI_URL || 'http://localhost:5175';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const W = 1920;
const H = 1080;
const DPR = 2;
const manifest = {generatedAt: new Date().toISOString(), shots: {}};

const NOW_ISO = new Date().toISOString();
const minsAgo = (m) => new Date(Date.now() - m * 60000).toISOString();
const todayStr = new Date().toISOString().slice(0, 10);
const fridayStr = (() => {
  const d = new Date();
  d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7 || 7));
  return d.toISOString().slice(0, 10);
})();

/* ----------------------- 报销整理业务演示数据（使用真实工具 code） ----------------------- */

const EXPENSE_PLAN_STEPS = [
  {order: 1, description: '在桌面「报销单_12月」目录检索本月 PDF 发票与报销明细', tool: 'file_search'},
  {order: 2, description: '读取票据金额、日期与事由，交叉核对重复票据', tool: 'office_read'},
  {order: 3, description: '在沙箱内汇总校验并生成《12月报销汇总.xlsx》与 Word 说明', tool: 'code_exec'},
  {order: 4, description: '在 DayMind 创建「周五 17:30 提交周报」日程与提醒', tool: 'daymind_create_task'},
];

const EXPENSE_USER_TEXT = '把桌面这周的报销单整理成表格，周五下班前提醒我交周报。';

SESSIONS.push({
  session_id: 'sess-expense',
  title: '12月报销汇总与周报提醒',
  agent_id: 1,
  project_id: 1,
  workspace_path: 'D:\\Work\\finance-desk',
  status: 'active',
  pinned: true,
  last_task_id: 1051,
  last_task_status: 'running',
  task_count: 1,
  message_count: 2,
  last_message_at: minsAgo(2),
  created_at: minsAgo(10),
  updated_at: minsAgo(1),
});

TASK_LIST.unshift({
  id: 1051,
  agent_id: 1,
  session_id: 'sess-expense',
  title: '整理 12 月报销单并建周报提醒',
  status: 'running',
  stage: 'working',
  command_mode: 'action',
  input_type: 'voice',
  pinned: true,
  created_at: minsAgo(3),
  updated_at: minsAgo(0.5),
  started_at: minsAgo(3),
  completed_at: null,
});

const baseExpenseDetail = {
  ...TASK_LIST[0],
  workspace_path: 'D:\\Work\\finance-desk',
  attachments: [],
  error_message: null,
  retry_count: 0,
  token_budget: null,
  tokens_used: 12480,
  budget_exceeded: false,
  input_text: EXPENSE_USER_TEXT,
  input_type: 'voice',
  plan_steps: EXPENSE_PLAN_STEPS,
  plan_hash: '7c9e2b41d08f3a6b5e12',
  plan_version: 1,
  permission_mode: 'workspace_write',
};

TASK_DETAILS[1051] = {
  ...baseExpenseDetail,
  status: 'running',
  result_summary: null,
  plan_progress: {
    total: 4, done: 2, skipped: 0, failed: 0, pending: 1, extra: 0, percent: 62,
    steps: [
      {order: 1, description: '检索桌面 12 月报销票据', status: 'done', evidence_step_order: 1},
      {order: 2, description: '读取并核对票据明细', status: 'done', evidence_step_order: 2},
      {order: 3, description: '沙箱汇总生成 Excel 与 Word', status: 'running', evidence_step_order: null},
      {order: 4, description: '创建 DayMind 周五提醒', status: 'pending', evidence_step_order: null},
    ],
  },
  steps: [
    {step_order: 1, step_type: 'search', tool_used: 'file_search', status: 'done', duration_ms: 860, description: '检索桌面报销单目录（24 张票据）', input_params: {pattern: '报销单_12月/*', recursive: true}, output_result: '找到 24 个文件（PDF 18 张、图片 6 张）'},
    {step_order: 2, step_type: 'action', tool_used: 'office_read', status: 'done', duration_ms: 2410, description: '读取票据金额与报销事由', input_params: {path: '/workspace/报销单_12月/'}, output_result: '已识别 24 笔：合计 ¥18,640.00'},
    {step_order: 3, step_type: 'action', tool_used: 'code_exec', status: 'running', duration_ms: 3200, description: '沙箱汇总校验并生成 Excel 明细表', input_params: {language: 'python'}, output_result: null},
  ],
};

MESSAGES['sess-expense'] = [
  {
    id: 6101,
    task_id: 1051,
    session_id: 'sess-expense',
    role: 'user',
    content: EXPENSE_USER_TEXT,
    created_at: minsAgo(3),
    metadata: {input_type: 'voice'},
  },
  {
    id: 6102,
    task_id: 1051,
    session_id: 'sess-expense',
    role: 'assistant',
    content: '收到，共找到 **24 张票据**。我先核对金额与事由，再生成报销汇总表并在 DayMind 建好周五提醒；汇总脚本需要执行命令时我会先请你确认。',
    created_at: minsAgo(2.8),
    metadata: null,
  },
];

const EXPENSE_OUTPUTS = [
  {id: 9101, task_id: 1051, user_id: 1, file_name: '12月报销汇总.xlsx', file_path: '/output/12月报销汇总.xlsx', file_type: 'xlsx', file_size: 28416, created_at: minsAgo(0.5)},
  {id: 9102, task_id: 1051, user_id: 1, file_name: '12月报销汇总说明.docx', file_path: '/output/12月报销汇总说明.docx', file_type: 'docx', file_size: 41280, created_at: minsAgo(0.4)},
];

/* ------------------------------ 浏览器注入脚本 ------------------------------ */

function initScript() {
  try {
    localStorage.setItem('verbot_profile', JSON.stringify({user_id: 1, id: 1, username: 'linxiao', nickname: '林晓', email: 'linxiao@verbot.ai', role: 'admin', expires_in: 7200}));
    localStorage.setItem('verbot-theme', 'dark');
    localStorage.setItem('verbot.onboarding.v1', JSON.stringify({completed: true, default_permission: 'workspace_write', model_id: 1, project_id: 1}));
    localStorage.setItem('verbot_voice_wake_listen', '1');
    localStorage.setItem('verbot_voice_wake_autosubmit', '0');
    localStorage.setItem('verbot.sidebar.collapsed', '0');
  } catch {}

  window.__wsList = [];
  class FakeWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      this._listeners = {};
      window.__wsList.push(this);
      setTimeout(() => {
        if (this.readyState !== 0) return;
        this.readyState = 1;
        if (this.onopen) this.onopen({type: 'open', target: this});
        for (const fn of this._listeners.open || []) fn({type: 'open', target: this});
      }, 80);
    }
    send(data) {
      try {
        if (typeof data === 'string' && data.includes('ping')) {
          setTimeout(() => {
            if (this.readyState !== 1) return;
            if (this.onmessage) this.onmessage({data: 'pong', type: 'message', target: this});
            for (const fn of this._listeners.message || []) fn({data: 'pong', type: 'message', target: this});
          }, 10);
        }
      } catch {}
    }
    close(code = 1000, reason = '') {
      this.readyState = 3;
      if (this.onclose) this.onclose({code, reason, wasClean: true, type: 'close'});
    }
    addEventListener(type, fn) {(this._listeners[type] = this._listeners[type] || []).push(fn);}
    removeEventListener(type, fn) {this._listeners[type] = (this._listeners[type] || []).filter((f) => f !== fn);}
    dispatchEvent() {return true;}
  }
  FakeWebSocket.CONNECTING = 0;
  FakeWebSocket.OPEN = 1;
  FakeWebSocket.CLOSING = 2;
  FakeWebSocket.CLOSED = 3;
  window.WebSocket = FakeWebSocket;

  window.__pushWs = (payload) => {
    const msg = JSON.stringify({timestamp: new Date().toISOString(), ...payload});
    let delivered = 0;
    for (const ws of window.__wsList) {
      if (ws.readyState !== 1) continue;
      const ev = {data: msg, type: 'message', target: ws};
      try {
        if (ws.onmessage) ws.onmessage(ev);
        for (const fn of ws._listeners.message || []) fn(ev);
        delivered++;
      } catch (e) {console.warn('pushWs err', e);}
    }
    return delivered;
  };

  window.__petHandlers = {};
  window.__TAURI__ = {
    core: {invoke: async (cmd) => (cmd === 'is_pet_window_visible' ? true : null)},
    event: {
      listen: async (event, handler) => {
        window.__petHandlers[event] = window.__petHandlers[event] || [];
        window.__petHandlers[event].push(handler);
        return () => {};
      },
      emit: async () => {},
    },
  };
  window.__emitPet = (ev, payload) => {
    const list = window.__petHandlers[ev] || [];
    for (const fn of list) {try {fn({event: ev, payload, id: 1});} catch (e) {console.warn('pet err', e);}}
    return list.length;
  };
}

/* --------------------------- 补充接口覆盖（LIFO 优先） --------------------------- */

async function installOverrides(page, state) {
  await page.route(
    (url) =>
      url.pathname.startsWith('/api/v1/integrations') ||
      url.pathname.startsWith('/api/v1/outputs') ||
      url.pathname.startsWith('/api/v1/sessions') ||
      url.pathname.startsWith('/api/v1/voice/wake/health') ||
      url.pathname.startsWith('/api/v1/tasks/'),
    async (route) => {
      const req = route.request();
      const u = new URL(req.url());
      const p = u.pathname;
      const method = req.method().toUpperCase();
      const origin = req.headers()['origin'] || 'http://localhost:5175';
      const cors = {
        'Access-Control-Allow-Origin': origin,
        'Access-Control-Allow-Credentials': 'true',
        'Access-Control-Allow-Methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
        'Access-Control-Allow-Headers': req.headers()['access-control-request-headers'] || 'Content-Type,Authorization,X-Verbot-CSRF',
      };
      if (method === 'OPTIONS') return route.fulfill({status: 204, headers: cors, body: ''});
      const ok = (data) => route.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({code: 200, message: 'ok', data})});

      if (p === '/api/v1/integrations/status') {
        return ok({
          python: {configured: true, reachable: true, detail: '已连接'},
          kwey: {configured: true, reachable: true, detail: '已连接'},
          daymind: {configured: true, reachable: true, detail: '已连接'},
          checked_at: new Date().toISOString(),
        });
      }
      if (p === '/api/v1/integrations/daymind/tasks') {
        return ok({
          configured: true,
          tasks: [
            {id: 'dm-1', title: '晨间阅读 30 分钟（习惯打卡）', date: todayStr, time: '09:00', completed: true},
            {id: 'dm-2', title: '部门月度复盘会（带报销表）', date: todayStr, time: '16:00', completed: false},
            {id: 'dm-3', title: '提交 12 月报销汇总与周报', date: todayStr, time: '17:30', completed: false},
          ],
        });
      }
      if (p === '/api/v1/integrations/dispatches') {
        return ok([
          {id: 31, task_id: state.taskId || 1051, target: 'kwey', title: '12月报销汇总说明.md（归档到知识库）', status: 'completed', external_ref: 'note-8821', created_at: minsAgo(0.4)},
        ]);
      }
      // 会话内任务列表与按会话过滤的任务列表都指向当前业务任务 1051
      if (method === 'GET' && (p === '/api/v1/tasks' && u.searchParams.get('session_id')) || /\/api\/v1\/sessions\/[^/]+\/tasks$/.test(p)) {
        const item = TASK_LIST.find((t) => t.id === state.taskId) || TASK_LIST[0];
        return ok({records: [item], items: [item], total: 1, page: 1, size: 50});
      }
      // 权限重hydrate 补拉必须返回活动审批，否则会覆盖 WS 推入的请求
      if (method === 'GET' && /^\/api\/v1\/tasks\/\d+\/permissions$/.test(p)) {
        return ok(state.permissions || []);
      }
      if (p === '/api/v1/outputs' && method === 'GET') {
        const tid = u.searchParams.get('task_id');
        const records = tid ? EXPENSE_OUTPUTS.filter((o) => o.task_id === Number(tid)) : EXPENSE_OUTPUTS;
        return ok({records, items: records, total: records.length, page: 1, size: 50});
      }
      if (p === '/api/v1/voice/wake/health') {
        const now = Date.now() / 1000;
        const active = state.wakeActive;
        return route.fulfill({
          status: 200,
          headers: {'Content-Type': 'application/json', ...cors},
          body: JSON.stringify({
            enabled: true,
            state: 'listening',
            daemon: {
              state: 'listening',
              state_label: active ? '收音中 · 正在听你的指令' : '监听中 · 说「你好沃博特」唤醒',
              stage: active ? 'command_capture' : 'passive_listening',
              wake_mode: 'local_kws',
              require_vad: true,
              pid: 28416,
            },
            presence: {listening: true, visible: true, voice_page_open: true, user_id: 1},
            queue_pending: 0,
            config: {
              wake_mode: 'local_kws',
              require_vad: true,
              keywords: ['你好沃博特'],
              keywords_score: 1.5,
              keywords_threshold: 0.25,
              utterance_max_s: 12,
              utterance_silence_s: 0.9,
              cooldown_s: 2.5,
            },
            metrics: {kws_detected: 32, asr_fallback_used: 0, vad_started: 118, echo_filtered: 0, false_wake: 0, wake_latency_p50_ms: 180},
            capture: active
              ? {active: true, stage: 'command_capture', started_at: now - 4.6, elapsed_s: 4.6, max_s: 12, remaining_s: 7.4, silence_s: 0.9, silence_remaining_s: null, partial_text: state.wakePartial || EXPENSE_USER_TEXT, in_speech: true, server_now: now}
              : {active: false, stage: 'passive_listening'},
          }),
        });
      }
      // 审批与计划回执成功
      if (method === 'POST' && /\/api\/v1\/tasks\/\d+\/(permission|confirm)/.test(p)) {
        return ok({ok: true, status: 'running'});
      }
      // 特定任务详情动态覆盖（如 done 态）
      const tm = p.match(/^\/api\/v1\/tasks\/(\d+)$/);
      if (tm && state.taskDetails && state.taskDetails[Number(tm[1])]) {
        return ok(state.taskDetails[Number(tm[1])]);
      }
      return route.fallback();
    }
  );
}

/* ------------------------------ 截图辅助函数 ------------------------------ */

async function docBox(locator) {
  const n = Math.min(await locator.count(), 12);
  for (let i = 0; i < n; i++) {
    const r = await locator.nth(i).evaluate((el) => {
      const b = el.getBoundingClientRect();
      if (b.width <= 0 || b.height <= 0 || el.offsetParent === null) return null;
      return {x: b.left + window.scrollX, y: b.top + window.scrollY, w: b.width, h: b.height};
    });
    if (r) return r;
  }
  return null;
}

async function normTargets(page, base, targetFns) {
  const targets = {};
  for (const [key, fn] of Object.entries(targetFns || {})) {
    try {
      const r = await fn();
      if (r && base && base.w > 0 && base.h > 0) {
        const x = (r.x - base.x) / base.w;
        const y = (r.y - base.y) / base.h;
        targets[key] = {
          x: Math.max(0, Math.min(1, x)),
          y: Math.max(0, Math.min(1, y)),
          w: Math.max(0.001, Math.min(1 - x, r.w / base.w)),
          h: Math.max(0.001, Math.min(1 - y, r.h / base.h)),
          label: String(r.label || '').replace(/\s+/g, ' ').slice(0, 80),
        };
      }
    } catch (e) {console.warn(`  target ${key} err:`, e.message);}
  }
  return targets;
}

async function findButtonBox(page, containerSel, textMatcherSrc) {
  return await page.evaluate(({containerSel, textMatcherSrc}) => {
    const re = new RegExp(textMatcherSrc);
    const roots = containerSel ? [...document.querySelectorAll(containerSel)] : [document.body];
    for (const root of roots) {
      const r0 = root.getBoundingClientRect();
      if (r0.width <= 0) continue;
      const btns = [...root.querySelectorAll('button, [role="button"]')];
      for (const b of btns) {
        const t = (b.innerText || b.textContent || '').trim();
        const br = b.getBoundingClientRect();
        if (br.width > 20 && br.height > 16 && re.test(t)) {
          return {x: br.left + window.scrollX, y: br.top + window.scrollY, w: br.width, h: br.height, label: t};
        }
      }
    }
    return null;
  }, {containerSel, textMatcherSrc});
}

async function findTextElBox(page, text) {
  return await page.evaluate((text) => {
    const all = [...document.querySelectorAll('div, span, pre, code, p, li')];
    const hits = all.filter((el) => (el.textContent || '').includes(text) && el.children.length <= 3);
    const el = hits.sort((a, b) => (a.textContent || '').length - (b.textContent || '').length)[0];
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return {x: b.left + window.scrollX, y: b.top + window.scrollY, w: b.width, h: b.height, label: el.textContent.trim().slice(0, 60)};
  }, text);
}

async function takeShot(page, name, {element, full = false, targets = {}, petBox = false, settleMs = 650}) {
  await page.evaluate(() => document.fonts && document.fonts.ready).catch(() => {});
  await page.waitForTimeout(settleMs);
  const outFile = path.join(outDir, `${name}.png`);
  let base;
  let transparent = false;
  if (element) {
    const loc = page.locator(element).first();
    await loc.scrollIntoViewIfNeeded().catch(() => {});
    await page.waitForTimeout(350);
    base = await docBox(loc);
    if (!base) throw new Error(`[${name}] element not found: ${element}`);
    await loc.screenshot({path: outFile, animations: 'allow'});
  } else if (petBox) {
    const box = await page.evaluate(({W, H}) => {
      const hit = document.querySelector('.pet-stage__hit') || document.querySelector('img');
      const bub = document.querySelector('.pet-bubble');
      const hr = hit ? hit.getBoundingClientRect() : {left: 800, right: 1120, width: 320, top: 80, bottom: 900};
      const br = bub && (bub.innerText || '').trim() ? bub.getBoundingClientRect() : null;
      const x1 = Math.max(0, Math.floor(Math.min(hr.left, br ? br.left : hr.left) - 40));
      const y1 = Math.max(0, Math.floor(Math.min(hr.top, br ? br.top : hr.top) - 30));
      const x2 = Math.min(W, Math.ceil(Math.max(hr.right, br ? br.right : hr.right) + 40));
      const y2 = Math.min(H, Math.ceil(Math.max(hr.bottom, br ? br.bottom : hr.bottom) + 24));
      return {x: x1, y: y1, width: x2 - x1, height: y2 - y1};
    }, {W, H});
    await page.screenshot({path: outFile, clip: box, omitBackground: true, animations: 'allow'});
    base = {x: box.x, y: box.y, w: box.width, h: box.height};
    transparent = true;
  } else {
    await page.screenshot({path: outFile, animations: 'allow'});
    base = {x: 0, y: 0, w: W, h: H};
  }
  const resolvedTargets = {};
  for (const [k, spec] of Object.entries(targets)) {
    let r = null;
    if (typeof spec === 'string') {
      const b = await docBox(page.locator(spec));
      if (b) r = {...b, label: (await page.locator(spec).first().innerText().catch(() => ''))};
    } else if (typeof spec === 'function') {
      r = await spec();
    }
    if (r) {
      const x = (r.x - base.x) / base.w;
      const y = (r.y - base.y) / base.h;
      resolvedTargets[k] = {
        x: Math.max(0, Math.min(1, x)),
        y: Math.max(0, Math.min(1, y)),
        w: Math.max(0.001, Math.min(1 - x, r.w / base.w)),
        h: Math.max(0.001, Math.min(1 - y, r.h / base.h)),
        label: String(r.label || '').replace(/\s+/g, ' ').slice(0, 90),
      };
    } else {
      console.warn(`  [warn] ${name} missing target ${k}`);
    }
  }
  manifest.shots[name] = {
    file: `ui/${name}.png`,
    imageWidth: Math.round(base.w * DPR),
    imageHeight: Math.round(base.h * DPR),
    transparent,
    targets: resolvedTargets,
  };
  console.log(`  ✓ ${name}: ${manifest.shots[name].imageWidth}x${manifest.shots[name].imageHeight} targets=${Object.keys(resolvedTargets).join(',')}`);
}

async function pushWs(page, payload, waitMs = 800) {
  const n = await page.evaluate((p) => window.__pushWs(p), payload);
  console.log(`  WS push ${payload.type} -> ${n} socket(s)`);
  await page.waitForTimeout(waitMs);
  return n;
}

/* --------------------------------- 主流程 --------------------------------- */

const browser = await chromium.launch({
  executablePath: CHROME,
  headless: true,
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--disable-gpu-vsync'],
});

async function newPage() {
  const context = await browser.newContext({viewport: {width: W, height: H}, deviceScaleFactor: DPR, locale: 'zh-CN', colorScheme: 'dark'});
  await context.addCookies([{name: 'verbot_access', value: 'mock-jwt-token', domain: 'localhost', path: '/'}]);
  await context.addInitScript(initScript);
  const page = await context.newPage();
  page.on('pageerror', (e) => console.warn('  [pageerror]', String(e).slice(0, 160)));
  await installApiMocks(page);
  const state = {taskId: 1051, wakeActive: false, wakePartial: EXPENSE_USER_TEXT, taskDetails: {}};
  await installOverrides(page, state);
  await page.route((url) => url.pathname === '/api/v1/tasks', async (route) => {
    const u = new URL(route.request().url());
    const origin = route.request().headers()['origin'] || 'http://localhost:5175';
    const cors = {'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Credentials': 'true', 'Access-Control-Allow-Headers': 'Content-Type,Authorization,X-Verbot-CSRF'};
    if (route.request().method() === 'OPTIONS') return route.fulfill({status: 204, headers: cors, body: ''});
    if (route.request().method() === 'GET' && u.searchParams.get('session_id')) {
      const item = TASK_LIST.find((t) => t.id === state.taskId) || TASK_LIST[0];
      return route.fulfill({status: 200, headers: {'Content-Type': 'application/json', ...cors}, body: JSON.stringify({code: 200, message: 'ok', data: {records: [item], items: [item], total: 1, page: 1, size: 50}})});
    }
    return route.fallback();
  });
  return {context, page, state};
}

try {
  /* 1. 全局计划确认弹窗（非工作台页面，真实 PlanReviewDialog） */
  {
    const {context, page} = await newPage();
    await page.goto(`${BASE}/needs-me`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(2200);
    await pushWs(page, {
      type: 'plan_review',
      data: {
        task_id: 1099,
        agent_id: 1,
        plan_hash: '7c9e2b41d08f3a6b5e12a9f04d3c8b21',
        plan_version: 1,
        steps: EXPENSE_PLAN_STEPS,
      },
    }, 1200);
    await page.waitForSelector('.el-dialog', {state: 'visible', timeout: 8000});
    const dlgBtn = (src) => () => findButtonBox(page, '.el-dialog', src);
    const dlgT = await docBox(page.locator('.el-dialog').first());
    await takeShot(page, 'v3-dialog-plan-full', {
      targets: {
        dialog: '.el-dialog',
        steps: '.el-dialog .plan',
        confirmBtn: dlgBtn('确认|同意|开始执行'),
      },
    });
    // 仅弹窗元素（用于独立卡片动画与 Morph）
    const loc = page.locator('.el-dialog').first();
    const base = await docBox(loc);
    await loc.screenshot({path: path.join(outDir, 'v3-plan-card.png'), animations: 'allow'});
    const confirmB = await findButtonBox(page, '.el-dialog', '确认|同意|开始执行');
    const rel = (r) => r && {
      x: (r.x - base.x) / base.w, y: (r.y - base.y) / base.h,
      w: r.w / base.w, h: r.h / base.h, label: r.label || '',
    };
    manifest.shots['v3-plan-card'] = {
      file: 'ui/v3-plan-card.png',
      imageWidth: Math.round(base.w * DPR),
      imageHeight: Math.round(base.h * DPR),
      transparent: false,
      targets: {confirmBtn: rel(confirmB)},
    };
    console.log('  ✓ v3-plan-card:', manifest.shots['v3-plan-card'].imageWidth, 'x', manifest.shots['v3-plan-card'].imageHeight, 'confirmBtn:', confirmB && confirmB.label);
    void dlgT;
    await context.close();
  }

  /* 2. 全局工具审批弹窗（真实 ToolPermissionDialog + beUI ToolApproval） */
  {
    const {context, page} = await newPage();
    await page.goto(`${BASE}/needs-me`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(2200);
    await pushWs(page, {
      type: 'tool_permission_request',
      data: {
        request_id: 'perm-exp-9001',
        task_id: 1099,
        agent_id: 1,
        tool: 'shell_exec',
        args: {command: 'python merge_expenses.py --month 2026-12 --out /output/12月报销汇总.xlsx', cwd: '/workspace'},
        workspace_path: 'D:/Work/finance-desk',
        risk: 'exec',
        expires_in: 120,
        reason: 'Shell 命令将在沙箱中运行，工作区只读；产出写入 /output。执行前需要你确认。',
      },
    }, 1500);
    // 找到包含审批标题的 dialog
    const dlgSel = '[data-v2a1-dialog]';
    await page.waitForSelector(dlgSel, {state: 'visible', timeout: 10000});
    await page.waitForTimeout(1200);
    const hasText = await page.evaluate(() => document.body.innerText.includes('允许一次'));
    console.log('  允许一次 文本存在:', hasText);
    const allowBtn = () => page.evaluate(() => {
      const root = document.querySelector('[data-v2a1-dialog]');
      const b = root && [...root.querySelectorAll('button')].find((x) => (x.innerText || '').trim() === '允许一次');
      if (!b) return null;
      const r = b.getBoundingClientRect();
      return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height, label: b.innerText.trim()};
    });
    const denyBtn = () => page.evaluate(() => {
      const root = document.querySelector('[data-v2a1-dialog]');
      const b = root && [...root.querySelectorAll('button')].find((x) => (x.innerText || '').trim() === '拒绝');
      if (!b) return null;
      const r = b.getBoundingClientRect();
      return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height, label: b.innerText.trim()};
    });
    const cmdBox = () => page.evaluate(() => {
      const root = document.querySelector('[data-v2a1-dialog]');
      if (!root) return null;
      const pres = [...root.querySelectorAll('pre, code')].filter((el) => (el.innerText || '').includes('merge_expenses'));
      const el = pres[0];
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height, label: el.innerText.slice(0, 50)};
    });

    await takeShot(page, 'v3-dialog-permission-full', {
      targets: {dialog: dlgSel, allowBtn, denyBtn, command: cmdBox},
    });
    const cardLoc = page.locator(dlgSel).first();
    const base = await docBox(cardLoc);
    await cardLoc.screenshot({path: path.join(outDir, 'v3-permission-card.png'), animations: 'allow'});
    const allowB = await allowBtn();
    const denyB = await denyBtn();
    const cmdB = await cmdBox();
    const rel = (r) => r && {
      x: (r.x - base.x) / base.w, y: (r.y - base.y) / base.h,
      w: r.w / base.w, h: r.h / base.h, label: r.label || '',
    };
    manifest.shots['v3-permission-card'] = {
      file: 'ui/v3-permission-card.png',
      imageWidth: Math.round(base.w * DPR),
      imageHeight: Math.round(base.h * DPR),
      transparent: false,
      targets: {allowBtn: rel(allowB), denyBtn: rel(denyB), command: rel(cmdB)},
    };
    console.log('  ✓ v3-permission-card:', manifest.shots['v3-permission-card'].imageWidth, 'x', manifest.shots['v3-permission-card'].imageHeight, 'allowBtn:', allowB && allowB.label);
    await context.close();
  }

  /* 3. 工作台内联审批卡（InlineToolApproval，不打断阅读的就地确认） */
  {
    const {context, page, state} = await newPage();
    const inlinePerm = {
      request_id: 'perm-inline-1051',
      task_id: 1051,
      approval_task_id: 1051,
      tool: 'shell_exec',
      args: {command: 'python merge_expenses.py --month 2026-12 --out /output/12月报销汇总.xlsx'},
      args_hash: 'b31f09c72d',
      policy_version: 'v2',
      workspace_path: 'D:/Work/finance-desk',
      risk: 'high',
      expires_in: 120,
      expires_at: new Date(Date.now() + 120000).toISOString(),
      reason: 'L2 断网沙箱执行汇总脚本，仅可写 /output',
    };
    await page.goto(`${BASE}/dashboard?task=1051`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(3200);
    state.permissions = [inlinePerm];
    await pushWs(page, {
      type: 'tool_permission_request',
      data: {...inlinePerm},
    }, 2200);
    // 把内联审批卡滚到聊天流可视区中央（内联审批在流底部）
    await page.evaluate(() => {
      const btns = [...document.querySelectorAll('button')].filter((b) => (b.innerText || '').trim() === '允许一次');
      if (btns[0]) btns[0].scrollIntoView({block: 'center'});
    });
    await page.waitForTimeout(900);
    await takeShot(page, 'v3-inline-approval-full', {
      full: true,
      targets: {
        allowBtn: () => findButtonBox(page, null, '^允许一次$'),
      },
    });
    // 裁出包含内联审批卡的聊天区卡片（向上找到包含「允许一次」的最近面板容器）
    const cardBox = await page.evaluate(() => {
      const btns = [...document.querySelectorAll('button')].filter((b) => (b.innerText || '').trim() === '允许一次' && b.getBoundingClientRect().width > 0);
      if (!btns.length) return null;
      let el = btns[0];
      while (el && el.parentElement) {
        const r = el.getBoundingClientRect();
        if (r.width > 520 && r.height > 200 && r.height < 760 && el.innerText.includes('操作许可')) return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height};
        el = el.parentElement;
      }
      return null;
    });
    if (cardBox) {
      await page.screenshot({path: path.join(outDir, 'v3-inline-approval-card.png'), clip: {x: cardBox.x, y: cardBox.y, width: cardBox.w, height: cardBox.h}, animations: 'allow'});
      const allowB = await findButtonBox(page, null, '^允许一次$');
      const denyB = await findButtonBox(page, null, '^拒绝$');
      const rel = (r) => r && {
        x: (r.x - cardBox.x) / cardBox.w, y: (r.y - cardBox.y) / cardBox.h,
        w: r.w / cardBox.w, h: r.h / cardBox.h, label: r.label || '',
      };
      manifest.shots['v3-inline-approval-card'] = {
        file: 'ui/v3-inline-approval-card.png',
        imageWidth: Math.round(cardBox.w * DPR),
        imageHeight: Math.round(cardBox.h * DPR),
        transparent: false,
        targets: {allowBtn: rel(allowB), denyBtn: rel(denyB)},
      };
      console.log('  ✓ v3-inline-approval-card:', manifest.shots['v3-inline-approval-card'].imageWidth, 'x', manifest.shots['v3-inline-approval-card'].imageHeight);
    }
    await context.close();
  }

  /* 4. 工作台内联计划卡（InlinePlanCard：计划先过目，确认再执行） */
  {
    const {context, page} = await newPage();
    // 把 task 1051 临时置为 planning 供计划卡展示
    TASK_DETAILS[1051].status = 'planning';
    await page.goto(`${BASE}/dashboard?task=1051`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(3200);
    await pushWs(page, {
      type: 'plan_review',
      data: {task_id: 1051, agent_id: 1, plan_hash: '7c9e2b41d08f3a6b5e12a9f04d3c8b21', plan_version: 1, steps: EXPENSE_PLAN_STEPS},
    }, 1500);
    await page.mouse.wheel(0, 900);
    await page.waitForTimeout(700);
    await page.waitForSelector('[data-inline-plan]', {state: 'visible', timeout: 6000}).catch(() => {});
    await takeShot(page, 'v3-inline-plan-full', {full: true, targets: {confirmBtn: '[data-inline-plan-decide="approve"]'}});
    await takeShot(page, 'v3-inline-plan-card', {
      element: '[data-inline-plan]',
      targets: {confirmBtn: '[data-inline-plan-decide="approve"]'},
    }).catch(async (e) => {
      console.warn('  [warn] inline plan card via selector failed, fallback clip:', e.message);
    });
    TASK_DETAILS[1051].status = 'running';
    await context.close();
  }

  /* 5. 任务完成 + 真实产出文件卡（TaskCompletionSummary + office_xlsx_write 产出） */
  {
    const doneDetail = {
      ...baseExpenseDetail,
      id: 1051,
      status: 'done',
      stage: 'ended',
      completed_at: minsAgo(0.3),
      duration_ms: 26500,
      result_summary: '已核对 24 笔报销共 ¥18,640.00（差旅 ¥12,480 / 招待 ¥6,160），生成 Excel 汇总明细与 Word 说明；DayMind 已建好周五 17:30 提醒，说明文档已同步到 Kwey 知识库。',
      plan_progress: {
        total: 4, done: 4, skipped: 0, failed: 0, pending: 0, extra: 0, percent: 100,
        steps: EXPENSE_PLAN_STEPS.map((s) => ({order: s.order, description: s.description, status: 'done', evidence_step_order: s.order})),
      },
      steps: [
        {step_order: 1, step_type: 'search', tool_used: 'file_search', status: 'done', duration_ms: 860, description: '检索桌面报销票据（24 张）', input_params: {}, output_result: '24 个文件'},
        {step_order: 2, step_type: 'action', tool_used: 'office_read', status: 'done', duration_ms: 2410, description: '读取并核对票据金额', input_params: {}, output_result: '合计 ¥18,640.00'},
        {step_order: 3, step_type: 'action', tool_used: 'code_exec', status: 'done', duration_ms: 4100, description: '沙箱汇总生成 Excel 与 Word', input_params: {language: 'python'}, output_result: '生成 2 个产出文件'},
        {step_order: 4, step_type: 'finish', tool_used: 'daymind_create_task', status: 'done', duration_ms: 520, description: '创建 DayMind 周五 17:30 提醒', input_params: {title: '提交 12 月报销汇总与周报'}, output_result: `已创建 ${fridayStr} 17:30 日程`},
      ],
    };
    const {context, page, state} = await newPage();
    state.taskDetails[1051] = doneDetail;
    TASK_DETAILS[1051] = doneDetail;
    TASK_LIST.find((t) => t.id === 1051).status = 'done';
    MESSAGES['sess-expense'][1].content = '已经做好了：**24 笔报销共 ¥18,640.00**（差旅 ¥12,480、招待 ¥6,160），Excel 明细表和 Word 说明都在产出目录里；周五 17:30 的提交提醒已建进 DayMind。';

    await page.goto(`${BASE}/dashboard?task=1051`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(3600);
    await page.mouse.wheel(0, 1200);
    await page.waitForTimeout(900);
    const csum = page.locator('[aria-label="任务完成摘要"]').first();
    const cnt = await csum.count();
    console.log('  完成摘要卡存在:', cnt);
    if (cnt) {
      await takeShot(page, 'v3-completion-card', {
        element: '[aria-label="任务完成摘要"]',
        targets: {
          artifacts: '[data-completion-artifacts]',
          firstFile: '[data-artifact-item]',
        },
      });
    }
    await takeShot(page, 'v3-completion-full', {full: true, targets: {}});
    // 右侧今日日程 DayMind 区域
    const asideBox = await page.evaluate(() => {
      const els = [...document.querySelectorAll('section, div, article')].filter((el) => (el.innerText || '').includes('今日日程') && el.getBoundingClientRect().width > 0);
      els.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
      for (const el of els) {
        const r = el.getBoundingClientRect();
        if (r.width >= 200 && r.width <= 620 && r.height >= 110 && r.height <= 560) {
          return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height};
        }
      }
      return null;
    });
    if (asideBox) {
      await page.screenshot({path: path.join(outDir, 'v3-daymind-panel.png'), clip: {x: asideBox.x, y: asideBox.y, width: asideBox.w, height: asideBox.h}, animations: 'allow'});
      const schedList = await findTextElBox(page, '提交 12 月报销汇总与周报');
      const rel = (r) => r && {x: (r.x - asideBox.x) / asideBox.w, y: (r.y - asideBox.y) / asideBox.h, w: r.w / asideBox.w, h: r.h / asideBox.h, label: r.label};
      manifest.shots['v3-daymind-panel'] = {
        file: 'ui/v3-daymind-panel.png',
        imageWidth: Math.round(asideBox.w * DPR),
        imageHeight: Math.round(asideBox.h * DPR),
        transparent: false,
        targets: {taskRow: rel(schedList)},
      };
      console.log('  ✓ v3-daymind-panel:', manifest.shots['v3-daymind-panel'].imageWidth, 'x', manifest.shots['v3-daymind-panel'].imageHeight, 'hasRow:', !!schedList);
    } else {
      console.warn('  [warn] daymind aside not found');
    }
    await context.close();
  }

  /* 6. 本地语音唤醒收音实时卡片（local_kws + command_capture 激活态） */
  {
    const {context, page, state} = await newPage();
    await context.addInitScript(() => {
      try {localStorage.setItem('verbot.insights.open', '1');} catch {}
    });
    state.wakeActive = true;
    wakeMock.captureActive = true;
    wakeMock.captureStage = 'command_capture';
    wakeMock.capturePartial = EXPENSE_USER_TEXT;
    wakeMock.captureElapsedS = 4.6;
    wakeMock.captureRemainingS = 7.4;
    await page.goto(`${BASE}/settings/voice`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(3200);
    // 确保唤醒监听开关开启
    await page.evaluate(() => {
      const el = document.querySelector('.el-switch');
      if (el && !el.classList.contains('is-checked')) el.click();
    });
    await page.waitForSelector('.voice-wake-capture--active', {state: 'visible', timeout: 8000});
    await page.waitForTimeout(600);
    await takeShot(page, 'v3-voice-capture-card', {
      element: '.voice-wake-capture',
      targets: {timer: '.voice-wake-capture__timer', track: '.voice-wake-capture__track', text: '.voice-wake-capture__text'},
    });
    await takeShot(page, 'v3-voice-panel', {
      element: '.voice__panel',
      targets: {captureCard: '.voice-wake-capture'},
    });
    await context.close();
  }

  /* 7. 桌宠悬浮球交付气泡（pet_say 语气：活干完了主动告诉你结果） */
  {
    const {context, page} = await newPage();
    await page.goto(`${BASE}/pet`, {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(2600);
    await page.evaluate(() => {
      window.__emitPet('pet://state', {state: 'speak', text: '报销表做好了，共 24 笔 ¥18,640。周五 17:30 我提醒你交。', level: 0.62, turn_id: 'deliver-1'});
    });
    await page.waitForTimeout(1800);
    const bubbleText = await page.evaluate(() => (document.querySelector('.pet-bubble')?.innerText || '').trim());
    console.log('  桌宠气泡文案:', bubbleText);
    const bubbleBox = () => page.evaluate(() => {
      const el = document.querySelector('.pet-bubble');
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return {x: b.left + window.scrollX, y: b.top + window.scrollY, w: b.width, h: b.height, label: el.innerText};
    });
    await takeShot(page, 'v3-pet-deliver', {
      petBox: true,
      settleMs: 200,
      targets: {bubble: bubbleBox, hit: '.pet-stage__hit'},
    });
    await context.close();
  }
} finally {
  await browser.close();
  fs.writeFileSync(path.join(root, 'src', 'ui-v3-manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
  console.log('\nManifest written -> src/ui-v3-manifest.json with', Object.keys(manifest.shots).length, 'shots.');
}
