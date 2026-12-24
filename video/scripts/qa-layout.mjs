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
console.log('bundle dir:', serveUrl);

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
page.on('pageerror', (e) => console.error('[pageerror]', e.message));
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
await new Promise((r) => setTimeout(r, 1200));

const globals = await page.evaluate(() => ({
  keys: Object.keys(window).filter((k) => k.startsWith('remotion_')),
  innerW: window.innerWidth,
  innerH: window.innerHeight,
  bodyText: document.body.innerText.slice(0, 200),
}));
console.log('Remotion globals:', JSON.stringify(globals, null, 2));

// 1) 初始化 bundle 为 composition 模式（与 render-still.js 完全一致）
await page.evaluate(() => {
  window.remotion_setBundleMode({
    type: 'composition',
    frameRange: null,
    compositionName: 'VerbotLaunch4K',
    serializedResolvedPropsWithSchema: '{}',
    compositionDurationInFrames: 840,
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

const probeFrames = [115, 320, 460, 548, 735];
const W = 3840;
const H = 2160;

for (let pi = 0; pi < probeFrames.length; pi++) {
  const f = probeFrames[pi];
  const seekOk = await page.evaluate(
    async ({frame, attempt}) => {
      window.remotion_setMediaEnabled(false, false);
      window.remotion_setFrame(frame, 'VerbotLaunch4K', attempt);
      for (let i = 0; i < 100; i++) {
        if (window.remotion_renderReady === true) break;
        await new Promise((r) => setTimeout(r, 50));
      }
      await document.fonts.ready;
      window.remotion_renderMediaSources?.onFrameReady?.();
      await new Promise((r) => setTimeout(r, 30));
      return window.remotion_renderReady;
    },
    {frame: f, attempt: pi + 1}
  );

  const report = await page.evaluate(
    ({W, H}) => {
      const all = Array.from(document.querySelectorAll('body *'));
      const textEls = [];
      for (const el of all) {
        const directText = Array.from(el.childNodes)
          .filter((n) => n.nodeType === Node.TEXT_NODE)
          .map((n) => n.textContent || '')
          .join('')
          .trim();
        if (!directText) continue;
        const cs = getComputedStyle(el);
        if (cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') < 0.12) continue;
        let p = el.parentElement;
        let hiddenByAncestor = false;
        while (p) {
          const pcs = getComputedStyle(p);
          if (pcs.display === 'none' || pcs.visibility === 'hidden' || parseFloat(pcs.opacity || '1') < 0.08) {
            hiddenByAncestor = true;
            break;
          }
          p = p.parentElement;
        }
        if (hiddenByAncestor) continue;
        const r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) continue;
        const eid = textEls.length;
        el.setAttribute('data-qa-id', String(eid));
        textEls.push({
          eid,
          el,
          text: directText.slice(0, 36),
          x: Math.round(r.left * 10) / 10,
          y: Math.round(r.top * 10) / 10,
          w: Math.round(r.width * 10) / 10,
          h: Math.round(r.height * 10) / 10,
          fs: cs.fontSize,
          tag: el.tagName,
        });
      }

      const outOfBounds = textEls.filter(
        (t) => t.x < -8 || t.y < -8 || t.x + t.w > W + 8 || t.y + t.h > H + 8
      );

      const overlaps = [];
      for (let i = 0; i < textEls.length; i++) {
        for (let j = i + 1; j < textEls.length; j++) {
          const a = textEls[i];
          const b = textEls[j];
          if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
          const ix = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
          const iy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
          if (ix > 8 && iy > 10) {
            overlaps.push({a: a.text, b: b.text, ix: Math.round(ix), iy: Math.round(iy), ax: a.x, ay: a.y, bx: b.x, by: b.y});
          }
        }
      }

      const maxX = textEls.length ? Math.max(...textEls.map((t) => t.x + t.w)) : 0;
      const fontOk = document.fonts.check('700 100px "Noto Sans SC"');
      return {
        seekReady: typeof window.remotion_renderReady !== 'undefined' ? window.remotion_renderReady : 'n/a',
        textCount: textEls.length,
        maxTextRight: Math.round(maxX),
        fontOk,
        outOfBounds,
        overlaps: overlaps.slice(0, 25),
        sample: textEls.map((t) => `${t.text}@${t.x},${t.y} (${t.w}x${t.h})`).slice(0, 55),
      };
    },
    {W, H}
  );

  console.log(`\n================ FRAME ${f} (t=${(f / 60).toFixed(2)}s, seek=${seekOk}) ================`);
  console.log(`fontOk=${report.fontOk} textEls=${report.textCount} maxTextRight=${report.maxTextRight}/${W} renderReady=${report.seekReady}`);
  if (report.outOfBounds.length) {
    console.log('OUT OF BOUNDS:');
    for (const o of report.outOfBounds) console.log(' ', JSON.stringify(o));
  } else {
    console.log('Out of bounds: none');
  }
  if (report.overlaps.length) {
    console.log('OVERLAPS:');
    for (const o of report.overlaps) console.log(' ', JSON.stringify(o));
  } else {
    console.log('Overlaps: none');
  }
  console.log('Sample positions:\n  ' + report.sample.join('\n  '));
}

await browser.close();
server.close();
