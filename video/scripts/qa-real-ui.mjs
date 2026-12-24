/**
 * 真实界面版视频（VerbotRealUI4K）逐帧几何与资源 QA：
 *  - 所有 <Img> 加载完成且 naturalWidth > 0
 *  - 左侧文案区与右侧真实界面窗口、悬浮球可见区域零重叠
 *  - 顶部 chrome 与界面窗口零重叠
 *  - 聚光标签不越出 4K 画布、不与左侧文案重叠
 *  - 文字不越出画布左右安全边界
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import puppeteer from 'puppeteer-core';
import {bundle} from '@remotion/bundler';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

const serveUrl = await bundle({
  entryPoint: path.join(root, 'src/index.ts'),
  publicDir: path.join(root, 'public'),
});

const mime = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.woff': 'font/woff',
  '.ttf': 'font/ttf',
  '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
};

const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  const rel = urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, '');
  const filePath = path.resolve(serveUrl, rel);
  if (!filePath.startsWith(path.resolve(serveUrl)) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
    res.statusCode = 404;
    res.end('not found');
    return;
  }
  res.setHeader('Content-Type', mime[path.extname(filePath).toLowerCase()] || 'application/octet-stream');
  res.setHeader('Access-Control-Allow-Origin', '*');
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
page.on('pageerror', (e) => {
  pageErrors.push(e.message);
  console.error('[pageerror]', e.message);
});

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
    type: 'composition',
    frameRange: null,
    compositionName: 'VerbotRealUI4K',
    serializedResolvedPropsWithSchema: '{}',
    compositionDurationInFrames: 2160,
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
});
await page.waitForFunction(() => typeof window.remotion_setFrame === 'function', {timeout: 15000});

const probeFrames = [
  40, 100, 170, 205, 260, 360, 440,
  485, 545, 640, 735,
  765, 830, 885, 935, 965, 1030, 1080,
  1105, 1180, 1250, 1300, 1380, 1430,
  1445, 1520, 1610, 1680, 1725,
  1745, 1810, 1870, 1940, 1970,
  1985, 2050, 2130,
];

let totalIssues = 0;
for (let pi = 0; pi < probeFrames.length; pi++) {
  const f = probeFrames[pi];
  await page.evaluate(
    async ({frame, attempt}) => {
      window.remotion_setMediaEnabled(false, false);
      window.remotion_setFrame(frame, 'VerbotRealUI4K', attempt);
      for (let i = 0; i < 120; i++) {
        if (window.remotion_renderReady === true) break;
        await new Promise((r) => setTimeout(r, 40));
      }
      await document.fonts.ready;
      window.remotion_renderMediaSources?.onFrameReady?.();
      await new Promise((r) => setTimeout(r, 40));
    },
    {frame: f, attempt: pi + 1}
  );

  const issues = await page.evaluate(() => {
    const out = [];
    const isShown = (el) => {
      let p = el;
      while (p) {
        const cs = getComputedStyle(p);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') < 0.04) return false;
        p = p.parentElement;
      }
      return true;
    };
    const intersectArea = (a, b) => {
      const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      return w > 0 && h > 0 ? w * h : 0;
    };

    // 1) 图片完整性
    for (const img of Array.from(document.querySelectorAll('img'))) {
      if (!isShown(img)) continue;
      if (!img.complete || img.naturalWidth === 0) out.push(`BROKEN_IMG: ${img.getAttribute('src')}`);
    }

    const copies = Array.from(document.querySelectorAll('[data-qa="copy"]')).filter(isShown).map((e) => e.getBoundingClientRect());
    const uis = Array.from(document.querySelectorAll('[data-qa="ui-box"]')).filter(isShown).map((e) => e.getBoundingClientRect());
    const pets = Array.from(document.querySelectorAll('[data-qa="pet-box"]')).filter(isShown).map((e) => e.getBoundingClientRect());
    const chromes = Array.from(document.querySelectorAll('[data-qa="chrome"]')).filter(isShown).map((e) => e.getBoundingClientRect());

    for (const u of uis) {
      if (u.left < 0 || u.top < 0 || u.right > 3840 || u.bottom > 2160) out.push(`UI_OUT_OF_CANVAS: ${JSON.stringify({l: u.left, t: u.top, r: u.right, b: u.bottom})}`);
      for (const c of copies) {
        const a = intersectArea(c, u);
        if (a > 100) out.push(`OVERLAP_COPY_UI: area=${Math.round(a)} copy=(${c.left},${c.top},${c.right},${c.bottom}) ui=(${u.left},${u.top},${u.right},${u.bottom})`);
      }
      for (const ch of chromes) {
        const a = intersectArea(ch, u);
        if (a > 100) out.push(`OVERLAP_CHROME_UI: area=${Math.round(a)}`);
      }
    }
    for (const p of pets) {
      for (const c of copies) {
        const a = intersectArea(c, p);
        if (a > 100) out.push(`OVERLAP_COPY_PET: area=${Math.round(a)}`);
      }
      for (const u of uis) {
        const a = intersectArea(p, u);
        if (a > 100) out.push(`OVERLAP_PET_UI: area=${Math.round(a)}`);
      }
    }

    // 2) 文案内部文字必须在左侧安全区 (x <= 1400)
    for (const box of document.querySelectorAll('[data-qa="copy"]')) {
      if (!isShown(box)) continue;
      const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = walker.nextNode())) {
        const txt = (n.textContent || '').trim();
        if (!txt) continue;
        const range = document.createRange();
        range.selectNodeContents(n);
        for (const r of range.getClientRects()) {
          if (r.width < 2 || r.height < 2) continue;
          if (r.left < 150 || r.right > 1405 || r.top < 180 || r.bottom > 2110) {
            out.push(`COPY_TEXT_BOUNDS: "${txt.slice(0, 18)}" rect=(${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)})`);
          }
        }
      }
    }

    // 3) 聚光标签可见且不越界、不与文案重叠
    for (const lab of Array.from(document.querySelectorAll('[data-qa="spot-label"]')).filter(isShown)) {
      const r = lab.getBoundingClientRect();
      if (r.width < 10) continue;
      if (r.left < 0 || r.right > 3840 || r.top < 0 || r.bottom > 2160) {
        out.push(`SPOT_LABEL_OFFSCREEN: "${(lab.textContent || '').slice(0, 20)}" rect=(${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)})`);
      }
      for (const c of copies) {
        if (intersectArea(r, c) > 50) out.push(`SPOT_LABEL_OVERLAP_COPY: "${(lab.textContent || '').slice(0, 20)}"`);
      }
    }

    return out;
  });

  if (issues.length) {
    totalIssues += issues.length;
    console.log(`[frame ${f}] ISSUES (${issues.length}):`, issues.slice(0, 6));
  } else {
    console.log(`[frame ${f}] OK`);
  }
}

console.log(`\nQA SUMMARY: checked ${probeFrames.length} frames, totalIssues=${totalIssues}, pageErrors=${pageErrors.length}`);
await browser.close();
server.close();
process.exit(totalIssues === 0 && pageErrors.length === 0 ? 0 : 2);
