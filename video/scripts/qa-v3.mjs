import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import puppeteer from 'puppeteer-core';
import {bundle} from '@remotion/bundler';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

const serveUrl = await bundle({entryPoint: path.join(root, 'src/index.ts'), publicDir: path.join(root, 'public')});
const mime = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8', '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.wav': 'audio/wav', '.png': 'image/png', '.jpg': 'image/jpeg'};
const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  const filePath = path.resolve(serveUrl, urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, ''));
  if (!filePath.startsWith(path.resolve(serveUrl)) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
    res.statusCode = 404; res.end('not found'); return;
  }
  res.setHeader('Content-Type', mime[path.extname(filePath).toLowerCase()] || 'application/octet-stream');
  res.end(fs.readFileSync(filePath));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const port = server.address().port;

const browser = await puppeteer.launch({executablePath: browserExecutable, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage', '--use-gl=angle'], defaultViewport: {width: 3840, height: 2160, deviceScaleFactor: 1}});
const page = await browser.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(e.message));
await page.evaluateOnNewDocument(() => {
  window.remotion_puppeteerTimeout = 30000;
  window.remotion_initialFrame = 0;
  window.remotion_attempt = 0;
  window.remotion_inputProps = '{}';
  window.remotion_envVariables = '{}';
  window.remotion_audioEnabled = false;
  window.remotion_videoEnabled = false;
  window.remotion_logLevel = 'info';
});
await page.goto(`http://127.0.0.1:${port}/`, {waitUntil: 'networkidle0'});
await new Promise((r) => setTimeout(r, 1000));
await page.evaluate(() => {
  window.remotion_setBundleMode({
    type: 'composition', frameRange: null, compositionName: 'VerbotVoiceAgent4K',
    serializedResolvedPropsWithSchema: '{}', compositionDurationInFrames: 1620,
    compositionFps: 60, compositionHeight: 2160, compositionWidth: 3840,
    compositionDefaultCodec: null, compositionDefaultOutName: null,
    compositionDefaultVideoImageFormat: 'png', compositionDefaultPixelFormat: 'yuv420p',
    compositionDefaultProResProfile: null, compositionDefaultSampleRate: 48000,
  });
});
await page.waitForFunction(() => typeof window.remotion_setFrame === 'function', {timeout: 20000});

const frames = process.env.QA_FRAMES ? process.env.QA_FRAMES.split(',').map(Number) : [210, 468, 630, 780, 1000, 1260, 1560];
const W = 3840, H = 2160;
let totalIssues = 0;
for (let pi = 0; pi < frames.length; pi++) {
  const f = frames[pi];
  const res = await page.evaluate(async ({frame, attempt, W, H}) => {
    window.remotion_setMediaEnabled(false, false);
    window.remotion_setFrame(frame, 'VerbotVoiceAgent4K', attempt);
    for (let i = 0; i < 100; i++) {
      if (window.remotion_renderReady === true) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    await document.fonts.ready;
    window.remotion_renderMediaSources?.onFrameReady?.();
    await new Promise((r) => setTimeout(r, 50));

    const visible = (el) => {
      let p = el;
      while (p && p.nodeType === 1) {
        const cs = getComputedStyle(p);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') < 0.08) return false;
        p = p.parentElement;
      }
      return true;
    };
    const rect = (el) => { const r = el.getBoundingClientRect(); return {x: r.left, y: r.top, w: r.width, h: r.height}; };
    const overlap = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

    // 1) 直接文字块碰撞与越界
    const texts = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      const dt = Array.from(el.childNodes).filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent || '').join('').trim();
      if (!dt || !visible(el)) continue;
      const r = rect(el);
      if (r.w < 1 || r.h < 1) continue;
      texts.push({el, t: dt.slice(0, 28), r});
    }
    const textOob = texts.filter((t) => t.r.x < -6 || t.r.y < -6 || t.r.x + t.r.w > W + 6 || t.r.y + t.r.h > H + 6).map((t) => `${t.t}@${Math.round(t.r.x)},${Math.round(t.r.y)}..${Math.round(t.r.x + t.r.w)}`);
    const textOverlap = [];
    for (let i = 0; i < texts.length; i++) {
      for (let j = i + 1; j < texts.length; j++) {
        const a = texts[i], b = texts[j];
        if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
        const ix = Math.min(a.r.x + a.r.w, b.r.x + b.r.w) - Math.max(a.r.x, b.r.x);
        const iy = Math.min(a.r.y + a.r.h, b.r.y + b.r.h) - Math.max(a.r.y, b.r.y);
        if (ix > 8 && iy > 10) textOverlap.push(`${a.t} <> ${b.t} (ix=${Math.round(ix)},iy=${Math.round(iy)})`);
      }
    }

    // 2) 标注/标签是否压到了 TargetRing（高亮框区域是真实 UI 关键内容，禁止遮挡）
    const callouts = Array.from(document.querySelectorAll('[data-callout-id]')).filter(visible).map((el) => ({id: el.getAttribute('data-callout-id'), el, r: rect(el)})).filter((c) => c.r.w > 2);
    const rings = Array.from(document.querySelectorAll('[data-ring-for]')).filter(visible).map((el) => ({id: el.getAttribute('data-ring-for'), el, r: rect(el)})).filter((c) => c.r.w > 2);
    const ringHits = [];
    for (const co of callouts) {
      for (const rg of rings) {
        if (co.el.contains(rg.el) || rg.el.contains(co.el)) continue;
        const area = overlap(co.r, rg.r);
        if (area > 600) ringHits.push(`${co.id} [${Math.round(co.r.x)},${Math.round(co.r.y)},${Math.round(co.r.w)}x${Math.round(co.r.h)}] -> ${rg.id} [${Math.round(rg.r.x)},${Math.round(rg.r.y)},${Math.round(rg.r.w)}x${Math.round(rg.r.h)}] (${Math.round(area)}px2)`);
      }
    }

    // 3) 图片完整加载与字体检查
    const brokenImgs = Array.from(document.querySelectorAll('img')).filter((im) => !im.complete || im.naturalWidth === 0).map((im) => im.src.split('/').pop());
    const fontOk = document.fonts.check('700 100px "Noto Sans SC"');
    return {textCount: texts.length, textOob, textOverlap, ringHits, brokenImgs, fontOk};
  }, {frame: f, attempt: pi + 1, W, H});
  const issues = res.textOob.length + res.textOverlap.length + res.ringHits.length + res.brokenImgs.length + (res.fontOk ? 0 : 1);
  totalIssues += issues;
  console.log(`\n[frame ${f}] issues=${issues} texts=${res.textCount} fontOk=${res.fontOk} brokenImgs=${res.brokenImgs.length}`);
  for (const k of ['textOob', 'textOverlap', 'ringHits', 'brokenImgs']) {
    if (res[k].length) console.log(`  ${k}:`, JSON.stringify(res[k]));
  }
}
console.log(`\nQA SUMMARY: pageErrors=${pageErrors.length} totalIssues=${totalIssues}`);
if (pageErrors.length) console.log(pageErrors);
await browser.close();
server.close();
