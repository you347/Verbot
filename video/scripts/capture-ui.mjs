/**
 * 捕获真实 Verbot 前端界面（不改前端一行代码）：
 *  - 1920x1080 CSS 视口 + deviceScaleFactor=2 → 3840x2160 原生 4K PNG
 *  - 元素截图（elementSelector）直接捕获真实卡片/整页内容区，避免大屏两侧留白
 *  - 归一化目标矩形基于文档坐标换算，与元素截图严格对齐
 */
import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {installApiMocks, wakeMock} from './ui-mocks.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const videoRoot = path.resolve(__dirname, '..');
const publicDir = path.join(videoRoot, 'public', 'ui');
fs.mkdirSync(publicDir, {recursive: true});

const BASE = process.env.VERBOT_UI_URL || 'http://localhost:5175';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const W = 1920;
const H = 1080;
const DPR = 2;
const only = process.argv.slice(2).filter((a) => !a.startsWith('--'));

export function initBrowserScript() {
  try {
    localStorage.setItem(
      'verbot_profile',
      JSON.stringify({
        user_id: 1,
        id: 1,
        username: 'linxiao',
        nickname: '林晓',
        email: 'linxiao@verbot.ai',
        role: 'admin',
        expires_in: 7200,
      })
    );
    localStorage.setItem('verbot-theme', 'dark');
    localStorage.setItem(
      'verbot.onboarding.v1',
      JSON.stringify({completed: true, default_permission: 'workspace_write', model_id: 1, project_id: 1})
    );
    localStorage.setItem('verbot_voice_wake_listen', '1');
    localStorage.setItem('verbot_voice_wake_autosubmit', '0');
    localStorage.setItem('verbot.sidebar.collapsed', '0');
    localStorage.removeItem('verbot.inbox.accepted');
  } catch {}

  class FakeWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      this._listeners = {};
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
    addEventListener(type, fn) {
      (this._listeners[type] = this._listeners[type] || []).push(fn);
    }
    removeEventListener(type, fn) {
      this._listeners[type] = (this._listeners[type] || []).filter((f) => f !== fn);
    }
    dispatchEvent() { return true; }
  }
  FakeWebSocket.CONNECTING = 0;
  FakeWebSocket.OPEN = 1;
  FakeWebSocket.CLOSING = 2;
  FakeWebSocket.CLOSED = 3;
  window.WebSocket = FakeWebSocket;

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
    for (const fn of list) {
      try { fn({event: ev, payload, id: 1}); } catch (e) { console.warn('pet handler err', e); }
    }
    return list.length;
  };
}

async function docRect(page, locator) {
  try {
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
  } catch {
    return null;
  }
}

async function normTarget(locator, base) {
  try {
  const r = await docRect(locator.page(), locator);
  if (!r || !base || base.w <= 0 || base.h <= 0) return null;
  return {
    x: Math.max(0, Math.min(1, (r.x - base.x) / base.w)),
    y: Math.max(0, Math.min(1, (r.y - base.y) / base.h)),
    w: Math.max(0, Math.min(1 - (r.x - base.x) / base.w, r.w / base.w)),
    h: Math.max(0, Math.min(1 - (r.y - base.y) / base.h, r.h / base.h)),
    label: (await locator.first().innerText().catch(() => '')).replace(/\s+/g, ' ').slice(0, 90),
  };
  } catch {
    return null;
  }
}

async function shot(page, manifest, name, spec = {}) {
  await page.evaluate(() => document.fonts && document.fonts.ready).catch(() => {});
  await page.waitForTimeout(spec.settleMs ?? 700);

  const errText = await page.evaluate(() => {
    const nodes = [...document.querySelectorAll('.el-message--error, .el-alert--error')];
    return nodes.map((n) => (n.textContent || '').trim()).filter(Boolean);
  });
  if (errText.length) console.warn(`  [warn] ${name} 错误提示:`, errText.join(' | '));

  const outFile = path.join(publicDir, `${name}.png`);
  let base = null;
  let imageWidth = W * DPR;
  let imageHeight = H * DPR;
  let transparent = false;

  if (spec.elementSelector) {
    // 元素截图：完整捕获该真实组件/页面容器，不留两侧空白
    const loc = page.locator(spec.elementSelector).first();
    await loc.scrollIntoViewIfNeeded().catch(() => {});
    await page.waitForTimeout(300);
    base = await docRect(page, loc);
    if (!base) throw new Error(`elementSelector not found or zero size: ${spec.elementSelector}`);
    await loc.screenshot({path: outFile, animations: 'allow'});
    imageWidth = Math.round(base.w * DPR);
    imageHeight = Math.round(base.h * DPR);
  } else if (spec.petClip) {
    // 悬浮球透明立绘截图：按角色命中区中心裁剪，并确保气泡完整包含在内
    const box = await page.evaluate(({W, H}) => {
      const hit = document.querySelector('.pet-stage__hit') || document.querySelector('.voice-avatar');
      const bub = document.querySelector('.pet-bubble');
      const hr = hit ? hit.getBoundingClientRect() : {left: 734, right: 1190, width: 456, top: 34, bottom: 1058};
      const br = bub && bub.innerText.trim() ? bub.getBoundingClientRect() : null;
      const cx = (hr.left + hr.right) / 2;
      const cw = 880;
      const x = Math.max(0, Math.round(cx - cw / 2));
      const top = Math.max(0, Math.round(Math.min(hr.top, br ? br.top : hr.top) - 36));
      const bottom = Math.min(H, Math.round(Math.max(hr.bottom, br ? br.bottom : hr.bottom) + 24));
      return {x, y: top, width: Math.min(cw, W - x), height: bottom - top};
    }, {W, H});
    await page.screenshot({path: outFile, clip: box, omitBackground: true, animations: 'allow'});
    base = {x: box.x, y: box.y, w: box.width, h: box.height};
    imageWidth = box.width * DPR;
    imageHeight = box.height * DPR;
    transparent = true;
  } else {
    await page.screenshot({path: outFile, animations: 'allow'});
    base = {x: 0, y: 0, w: W, h: H};
  }

  const targets = {};
  for (const [key, sel] of Object.entries(spec.targets || {})) {
    const loc = typeof sel === 'string' ? page.locator(sel) : sel;
    const r = await normTarget(loc, base);
    if (r) targets[key] = r;
  }

  const bodyLen = await page.evaluate(() => (document.body.innerText || '').length);
  const sizeKb = Math.round(fs.statSync(outFile).size / 1024);
  manifest.shots[name] = {
    file: `ui/${name}.png`,
    imageWidth,
    imageHeight,
    transparent,
    targets,
  };
  console.log(
    `[ok] ${name} -> ${sizeKb} KB (${imageWidth}x${imageHeight}), bodyChars=${bodyLen}, targets=[${Object.entries(targets)
      .map(([k, v]) => `${k}(${v.label.slice(0, 26)})`)
      .join('; ')}]${errText.length ? ' ERR:' + errText.join('|') : ''}`
  );
}

async function safeRun(label, fn) {
  try {
    await fn();
  } catch (e) {
    console.error(`[FAILED] ${label}: ${e.message}`);
  }
}

(async () => {
  const browser = await chromium.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist', '--disable-dev-shm-usage', '--font-render-hinting=none'],
  });
  const context = await browser.newContext({
    viewport: {width: W, height: H},
    deviceScaleFactor: DPR,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    colorScheme: 'dark',
    reducedMotion: 'reduce',
  });
  await context.addInitScript(initBrowserScript);
  await context.addCookies([
    {name: 'verbot_access', value: 'mock-cookie-token', domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Strict'},
  ]);
  const unmatched = new Set();

  const makePage = async (urlPath, extraWait = 2600) => {
    const page = await context.newPage();
    await installApiMocks(page, {onUnmatched: (m) => unmatched.add(m)});
    page.on('pageerror', (e) => console.warn(`  [pageerror ${urlPath}]`, String(e.message || e).slice(0, 180)));
    await page.goto(`${BASE}${urlPath}`, {waitUntil: 'domcontentloaded', timeout: 45000});
    await page.waitForFunction(() => document.querySelector('#app') && document.querySelector('#app').children.length > 0, null, {timeout: 25000});
    await page.waitForTimeout(extraWait);
    return page;
  };

  const manifest = {generatedAt: new Date().toISOString(), shots: {}};
  const want = (n) => only.length === 0 || only.includes(n);

  // 1. 工作台首页 + 输入指令（全屏 3840x2160）
  await safeRun('workbench', async () => {
    const page = await makePage('/dashboard', 3000);
    if (want('workbench-home')) {
      const userTxt = await page.evaluate(() => document.body.innerText.includes('林晓'));
      console.log(`  [check] 侧边栏显示用户昵称「林晓」: ${userTxt}`);
      await shot(page, manifest, 'workbench-home', {
        targets: {
          composer: page.locator('.composer').last(),
          projectTree: page.locator('aside').first(),
        },
      });
    }
    if (want('voice-typing')) {
      const ta = page.locator('textarea[placeholder*="描述你想完成"]').first();
      await ta.click({timeout: 8000});
      await ta.fill('整理今天的例会纪要，对比 5 家竞品最新价格，五点前把周报放到产出目录');
      await page.waitForTimeout(500);
      await shot(page, manifest, 'voice-typing', {
        settleMs: 200,
        targets: {
          composer: page.locator('.composer').last(),
          input: ta,
        },
      });
    }
    await page.close();
  });

  // 2. 会话执行中（全屏 3840x2160：聊天流 + 右侧执行摘要面板）
  await safeRun('task-running', async () => {
    const page = await makePage('/dashboard?task=1024', 3800);
    await shot(page, manifest, 'task-running', {
      targets: {
        tracker: page.locator('.tracker.vb-tracker'),
        center: page.locator('.wb__center'),
        composer: page.locator('.wb__composer'),
      },
    });
    await page.close();
  });

  // 3. 悬浮球唤醒与播报（透明 PNG，可叠在桌面场景）
  await safeRun('pet', async () => {
    const page = await makePage('/pet', 3200);
    await page.waitForSelector('.voice-avatar', {timeout: 15000});
    if (want('pet-listen')) {
      await page.evaluate(() => {
        window.__emitPet('pet://visible', {visible: true});
        window.__emitPet('pet://action', {emotion: 'listening', text: '聆听中'});
        window.__emitPet('pet://state', {state: 'listen', text: '我在听，请说……', level: 0.72, turn_id: 101});
      });
      await shot(page, manifest, 'pet-listen', {
        settleMs: 1800,
        petClip: true,
        targets: {bubble: '.pet-bubble', avatar: '.voice-avatar'},
      });
    }
    if (want('pet-reply')) {
      await page.evaluate(() => {
        window.__emitPet('pet://action', {emotion: 'happy', text: '已为你办好'});
        window.__emitPet('pet://state', {
          state: 'speak',
          text: '周报已放进产出目录；竞品 A 降价 15%，提案已放到「需要我」，等你确认。',
          level: 0.82,
          turn_id: 102,
        });
      });
      await shot(page, manifest, 'pet-reply', {
        settleMs: 1600,
        petClip: true,
        targets: {bubble: '.pet-bubble', avatar: '.voice-avatar'},
      });
    }
    await page.close();
  });

  // 4. 语音中心：收音进度条/倒计时/实时转写 + 唤醒指令落入输入框（截取整个 voice-page 两栏容器）
  await safeRun('voice', async () => {
    if (!want('voice-capture') && !want('voice-filled')) return;
    wakeMock.pendingItems.length = 0;
    wakeMock.claimedIds.clear();
    wakeMock.ackedIds.clear();
    wakeMock.captureActive = false;

    if (want('voice-capture')) {
      const page = await makePage('/settings/voice', 3000);
      wakeMock.captureActive = true;
      wakeMock.captureStage = 'command_capture';
      wakeMock.capturePartial = '帮我把今天的例会纪要和竞品对比整理成一页周报';
      wakeMock.captureElapsedS = 2.4;
      wakeMock.captureRemainingS = 9.6;
      // 等页面自身的 1s 轮询把新 health 拉进去
      await page.waitForSelector('.voice-wake-capture--active', {timeout: 8000});
      await page.waitForTimeout(400);
      const statusTxt = await page.locator('.voice-wake-capture').innerText();
      console.log('  [check] voice-capture 卡片文案:', statusTxt.replace(/\s+/g, ' '));
      await shot(page, manifest, 'voice-capture', {
        settleMs: 100,
        elementSelector: '.voice__panel',
        targets: {
          captureCard: '.voice-wake-capture',
          timer: '.voice-wake-capture__timer',
        },
      });
      await page.close();
    }

    if (want('voice-filled')) {
      wakeMock.captureActive = false;
      wakeMock.pendingItems.length = 0;
      wakeMock.claimedIds.clear();
      wakeMock.ackedIds.clear();
      // 进页面前即放入队列，让页面首轮轮询自然认领并触发真实 claim/ack/toast 链路
      wakeMock.pendingItems = [{
        request_id: 'wake-demo-0001',
        text: '帮我把今天的例会纪要和竞品对比整理成一页周报',
        matched: '你好沃博特',
        at: Date.now() / 1000,
        user_id: 1,
        state: 'pending',
        task_id: null,
      }];
      const page = await makePage('/settings/voice', 1200);
      await page
        .waitForFunction(() => {
          const tas = [...document.querySelectorAll('textarea')];
          const ta = tas.find((t) => (t.value || '').includes('例会纪要')) || document.querySelector('.voice__panel textarea');
          return ta && ta.value.includes('例会纪要');
        }, null, {timeout: 20000, polling: 40})
        .catch(() => console.warn('  [warn] voice-filled 文本框未及时填入唤醒文本'));
      await page.locator('.voice__panel').scrollIntoViewIfNeeded().catch(() => {});
      const txt = await page.locator('.voice__panel textarea').first().inputValue().catch(() => '');
      console.log('  [check] voice-filled 识别文本框内容:', txt);
      const toastTxt = await page.evaluate(() => [...document.querySelectorAll('.el-message')].map((e) => e.textContent || '').join(' | '));
      console.log('  [check] voice-filled 当前 toast:', toastTxt);
      await shot(page, manifest, 'voice-filled', {
        settleMs: 0,
        elementSelector: '.voice__panel',
        targets: {
          recognized: page.locator('.voice__panel textarea').first(),
          captureCard: '.voice-wake-capture',
        },
      });
      await page.close();
    }
  });

  // 5. 需要我收件箱 + 自主中心提案批准（元素截图，紧凑聚焦）
  await safeRun('needs-me', async () => {
    if (!want('needs-me')) return;
    const page = await makePage('/needs-me', 3000);
    await shot(page, manifest, 'needs-me', {
      elementSelector: '.needs',
      targets: {
        body: '.needs__body',
        firstGroup: '.needs__groups .grp',
      },
    });
    await page.close();
  });
  await safeRun('autonomy-inbox', async () => {
    if (!want('autonomy-inbox')) return;
    const page = await makePage('/autonomy', 3000);
    const seg = page.locator('.el-radio-button', {hasText: '待审核'}).first();
    if (await seg.count()) {
      await seg.click();
      await page.waitForTimeout(1200);
    }
    await shot(page, manifest, 'autonomy-inbox', {
      elementSelector: '.lp',
      targets: {
        approveBtn: page.getByRole('button', {name: '批准', exact: true}).first(),
        listArea: page.locator('.lp__content, .el-table').last(),
      },
    });
    await page.close();
  });

  // 6. 定时任务 / 记忆 / 简报 / 产出（元素截图）
  await safeRun('schedules', async () => {
    if (!want('schedules')) return;
    const page = await makePage('/schedules', 2600);
    await shot(page, manifest, 'schedules', {
      elementSelector: '.lp',
      targets: {
        table: '.el-table',
        firstRow: '.el-table__body tr',
      },
    });
    await page.close();
  });
  await safeRun('memory', async () => {
    if (!want('memory')) return;
    const page = await makePage('/memory', 3000);
    await shot(page, manifest, 'memory', {
      elementSelector: '.st__content',
      targets: {
        content: '.st__content',
      },
    });
    await page.close();
  });
  await safeRun('reports', async () => {
    if (!want('reports')) return;
    const page = await makePage('/reports', 2600);
    await shot(page, manifest, 'reports', {
      elementSelector: '.lp',
      targets: {
        grid: '.rp-grid',
        firstCard: '.rp-card',
      },
    });
    await page.close();
  });

  const manifestPath = path.join(videoRoot, 'src', 'ui-manifest.json');
  if (only.length > 0 && fs.existsSync(manifestPath)) {
    try {
      const prev = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
      manifest.shots = {...prev.shots, ...manifest.shots};
    } catch {}
  }
  fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2), 'utf8');
  console.log(`[manifest] 写入 src/ui-manifest.json，共 ${Object.keys(manifest.shots).length} 张截图`);
  if (unmatched.size) console.log('[unmatched APIs]', [...unmatched].slice(0, 30));

  await browser.close();
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
