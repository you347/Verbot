import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderMedia, renderStill, selectComposition} from '@remotion/renderer';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

// 规避系统临时目录权限/锁冲突，所有临时帧写到 video/.tmp
const tmpDir = path.join(root, '.tmp');
fs.mkdirSync(tmpDir, {recursive: true});
process.env.TEMP = tmpDir;
process.env.TMP = tmpDir;

const args = process.argv.slice(2);
const is1080 = args.includes('--1080');
const isStills = args.includes('--stills');
const cIdx = args.indexOf('--concurrency');
const concurrency = cIdx >= 0 ? Number(args[cIdx + 1]) : 6;

const compositionId = is1080 ? 'VerbotFeatureShowcase1080' : 'VerbotFeatureShowcase4K';
const outDir = path.join(root, 'out');
fs.mkdirSync(outDir, {recursive: true});

console.log(`[render-v4] Bundling for ${compositionId}...`);
const serveUrl = await bundle({
  entryPoint: path.join(root, 'src/index.ts'),
  publicDir: path.join(root, 'public'),
});

const comp = await selectComposition({
  serveUrl,
  id: compositionId,
  browserExecutable,
});
console.log(`[render-v4] Composition ${compositionId}: ${comp.width}x${comp.height}, ${comp.durationInFrames} frames, ${comp.fps}fps`);

if (isStills) {
  const stillDir = path.join(outDir, 'v4-stills');
  fs.mkdirSync(stillDir, {recursive: true});
  // 17 个子镜头各抽 1 张代表性 4K 静帧
  const stills = [
    {name: '01-fan-overview', frame: 200},
    {name: '02-workbench-intro', frame: 430},
    {name: '03-voice-ripple-timer', frame: 240},
    {name: '04-voice-fly-in', frame: 540 + 80},
    {name: '05-plan-blueprint', frame: 1200 + 200},
    {name: '06-plan-inline', frame: 1200 + 540},
    {name: '07-approval-split', frame: 1860 + 170},
    {name: '08-approval-spotlight', frame: 1860 + 600},
    {name: '09-autonomy-drawer', frame: 2700 + 170},
    {name: '10-needs-me-drawer', frame: 2700 + 460},
    {name: '11-agents-track', frame: 3300 + 200},
    {name: '12-agents-crop', frame: 3300 + 520},
    {name: '13-schedule-timeline', frame: 3960 + 180},
    {name: '14-reports-reveal', frame: 3960 + 420},
    {name: '15-ecosystem', frame: 3960 + 680},
    {name: '16-memory-fan', frame: 4740 + 160},
    {name: '17-pet-breakframe', frame: 4740 + 420},
    {name: '18-finale-mosaic', frame: 4740 + 600},
  ];
  for (const s of stills) {
    const out = path.join(stillDir, `${s.name}.png`);
    await renderStill({
      composition: comp,
      serveUrl,
      output: out,
      frame: s.frame,
      browserExecutable,
      chromiumOptions: {gl: 'angle'},
      timeoutInMilliseconds: 180000,
    });
    console.log(`[still] ${s.name}.png (frame ${s.frame})`);
  }
  console.log(`[render-v4] All stills written to ${stillDir}`);
  process.exit(0);
}

const outPath = path.join(
  outDir,
  is1080 ? 'verbot-feature-showcase-1080p.mp4' : 'verbot-feature-showcase-4k.mp4'
);

const t0 = Date.now();
let lastLoggedPct = -1;
await renderMedia({
  composition: comp,
  serveUrl,
  codec: 'h264',
  crf: 16,
  pixelFormat: 'yuv420p',
  imageFormat: 'jpeg',
  jpegQuality: 96,
  audioCodec: 'aac',
  audioBitrate: '256k',
  outputLocation: outPath,
  browserExecutable,
  chromiumOptions: {gl: 'angle'},
  concurrency,
  timeoutInMilliseconds: 180000,
  disallowParallelEncoding: true,
  onProgress: ({progress, renderedFrames}) => {
    const pct = Math.floor(progress * 100);
    if (pct >= lastLoggedPct + 5) {
      lastLoggedPct = pct;
      const elapsed = ((Date.now() - t0) / 1000).toFixed(0);
      console.log(`[render-v4] ${pct}% (${renderedFrames}/${comp.durationInFrames}) elapsed=${elapsed}s`);
    }
  },
});

console.log(`[render-v4] DONE -> ${outPath} in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
