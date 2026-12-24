import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import puppeteer from 'puppeteer-core';
import {bundle} from '@remotion/bundler';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const DURATION = 5400;
const COMP_ID = 'VerbotFeatureShowcase4K';

const serveUrl = await bundle({entryPoint: path.join(root, 'src/index.ts'), publicDir: path.join(root, 'public')});
const mime = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.woff': 'font/woff',
  '.ttf': 'font/ttf',
  '.wav': 'audio/wav',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
};
const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  const filePath = path.resolve(serveUrl, urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, ''));
  if (!filePath.startsWith(path.resolve(serveUrl)) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
    res.statusCode = 404;
    res.end('not found');
    return;
  }
  res.setHeader('Content-Type', mime[path.extname(filePath).toLowerCase()] || 'application/octet-stream');
  res.end(fs.readFileSync(filePath));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const port = server.address().port;

const browser = await puppeteer.launch({
  executablePath: browserExecutable,
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--use-gl=angle'],
  defaultViewport: {width: 3840, height: 2160, deviceScaleFactor: 1},
});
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
await page.evaluate(({id, dur}) => {
  window.remotion_setBundleMode({
    type: 'composition',
    frameRange: null,
    compositionName: id,
    serializedResolvedPropsWithSchema: '{}',
    compositionDurationInFrames: dur,
    compositionFps: 60,
    compositionHeight: 2160,
    compositionWidth: 3840,
    compositionDefaultCodec: null,
    compositionDefaultOutName: null,
    compositionDefaultVideoImageFormat: 'png',
    compositionDefaultPixelFormat: 'yuv420p',
    compositionDefaultProResProfile: null,
    compositionDefaultSampleRate: 48000,
  });
}, {id: COMP_ID, dur: DURATION});
await page.waitForFunction(() => typeof window.remotion_setFrame === 'function', {timeout: 20000});

// 覆盖全部 17 个子镜头的稳定态与多阶段展开态
const frames = [
  180, 425,
  180, 360, 540, 1080,
  1390, 1590, 1770,
  2050, 2540,
  2890, 3200,
  3510, 3830,
  4140, 4380, 4660,
  4910, 5180, 5340,
];
const W = 3840, H = 2160;
let totalIssues = 0;
for (let pi = 0; pi < frames.length; pi++) {
  const f = frames[pi];
  const res = await page.evaluate(async ({frame, attempt, compId, dur, W, H}) => {
    window.remotion_setMediaEnabled(false, false);
    window.remotion_setBundleMode({
      type: 'composition',
      frameRange: null,
      compositionName: compId,
      serializedResolvedPropsWithSchema: '{}',
      compositionDurationInFrames: dur,
      compositionFps: 60,
      compositionHeight: 2160,
      compositionWidth: 3840,
      compositionDefaultCodec: null,
      compositionDefaultOutName: null,
      compositionDefaultVideoImageFormat: 'png',
      compositionDefaultPixelFormat: 'yuv420p',
      compositionDefaultProResProfile: null,
      compositionDefaultSampleRate: 48000,
    });
    window.remotion_setFrame(frame, compId, attempt);
    for (let i = 0; i < 100; i++) {
      if (window.remotion_renderReady === true) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    await document.fonts.ready;
    window.remotion_renderMediaSources?.onFrameReady?.();
    await new Promise((r) => setTimeout(r, 60));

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
    const overlap = (a, b) =>
      Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
      Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

    const texts = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      const dt = Array.from(el.childNodes)
        .filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent || '')
        .join('')
        .trim();
      if (!dt || !visible(el)) continue;
      const r = rect(el);
      if (r.w < 1 || r.h < 1) continue;
      texts.push({el, t: dt.slice(0, 28), r});
    }
    const textOob = texts
      .filter((t) => t.r.x < -6 || t.r.y < -6 || t.r.x + t.r.w > W + 6 || t.r.y + t.r.h > H + 6)
      .map((t) => `${t.t}@${Math.round(t.r.x)},${Math.round(t.r.y)}..${Math.round(t.r.x + t.r.w)}`);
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

    const rings = Array.from(document.querySelectorAll('[data-ring-for]'))
      .filter(visible)
      .map((el) => ({id: el.getAttribute('data-ring-for'), r: rect(el)}))
      .filter((c) => c.r.w > 2);
    // 文字直接压到高亮真实 UI 目标框区域上也算遮挡
    const textRingHits = [];
    for (const t of texts) {
      for (const rg of rings) {
        const area = overlap(t.r, rg.r);
        if (area > 600) textRingHits.push(`"${t.t}" -> ${rg.id} (${Math.round(area)}px2)`);
      }
    }

    const brokenImgs = Array.from(document.querySelectorAll('img'))
      .filter((im) => !im.complete || im.naturalWidth === 0)
      .map((im) => im.src.split('/').pop());
    const fontOk = document.fonts.check('700 100px "Noto Sans SC"');
    return {textCount: texts.length, textOob, textOverlap, textRingHits, brokenImgs, fontOk};
  }, {frame: f, attempt: pi + 1, compId: COMP_ID, dur: DURATION, W, H});
  const issues =
    res.textOob.length + res.textOverlap.length + res.textRingHits.length + res.brokenImgs.length + (res.fontOk ? 0 : 1);
  totalIssues += issues;
  console.log(`[frame ${f}] issues=${issues} texts=${res.textCount} fontOk=${res.fontOk} brokenImgs=${res.brokenImgs.length}`);
  for (const k of ['textOob', 'textOverlap', 'textRingHits', 'brokenImgs']) {
    if (res[k].length) console.log(`  ${k}:`, JSON.stringify(res[k]));
  }
}
console.log(`\nQA V4 SUMMARY: pageErrors=${pageErrors.length} totalIssues=${totalIssues}`);
if (pageErrors.length) console.log(pageErrors);
await browser.close();
server.close();
process.exit(totalIssues === 0 && pageErrors.length === 0 ? 0 : 1);
