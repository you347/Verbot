import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderMedia, selectComposition} from '@remotion/renderer';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

// Windows 下 ffmpeg.exe 写入系统 %TEMP% 会被安全策略拒绝（Permission denied / pipe EOF），
// 因此把 TEMP/TMP 重定向到工程内可写目录，保证音视频编码与混流正常。
const tmpDir = path.join(root, '.tmp');
fs.mkdirSync(tmpDir, {recursive: true});
process.env.TEMP = tmpDir;
process.env.TMP = tmpDir;
process.env.TMPDIR = tmpDir;

const args = process.argv.slice(2);
const compositionId = args.includes('--1080') ? 'VerbotLaunch1080' : 'VerbotLaunch4K';
let outName =
  compositionId === 'VerbotLaunch1080'
    ? 'verbot-launch-sample-1080p.mp4'
    : 'verbot-launch-sample-4k.mp4';

let frameRange = null;
const rangeIdx = args.indexOf('--range');
if (rangeIdx !== -1 && args[rangeIdx + 1]) {
  const [s, e] = args[rangeIdx + 1].split('-').map((x) => Number(x));
  frameRange = [s, e];
  outName = outName.replace('.mp4', `-part-${s}-${e}.mp4`);
}

const concurrencyArg = args.indexOf('--concurrency');
const concurrency =
  concurrencyArg !== -1 && args[concurrencyArg + 1]
    ? Number(args[concurrencyArg + 1])
    : 4;

const codecArg = args.indexOf('--codec');
const codec = codecArg !== -1 && args[codecArg + 1] ? args[codecArg + 1] : 'h264';

const outDir = path.join(root, 'out');
fs.mkdirSync(outDir, {recursive: true});
const outPath = path.join(outDir, outName);

try {
  console.log(`[render] Bundling for ${compositionId}...`);
  const serveUrl = await bundle({
    entryPoint: path.join(root, 'src/index.ts'),
    publicDir: path.join(root, 'public'),
  });

  const comp = await selectComposition({
    serveUrl,
    id: compositionId,
    browserExecutable,
    logLevel: 'info',
  });

  const t0 = Date.now();
  let lastLoggedPct = -1;
  await renderMedia({
    composition: comp,
    serveUrl,
    codec,
    crf: 16,
    pixelFormat: 'yuv420p',
    imageFormat: 'jpeg',
    jpegQuality: 96,
    audioCodec: 'aac',
    audioBitrate: '256k',
    outputLocation: outPath,
    browserExecutable,
    frameRange,
    disallowParallelEncoding: true,
    disableSharedMemoryCapture: true,
    logLevel: args.includes('--verbose') ? 'verbose' : 'info',
    chromiumOptions: {gl: 'angle', disableWebSecurity: false},
    concurrency,
    timeoutInMilliseconds: 240000,
    onProgress: ({progress, renderedFrames}) => {
      const pct = Math.floor(progress * 100);
      if (pct >= lastLoggedPct + 5) {
        lastLoggedPct = pct;
        const elapsed = ((Date.now() - t0) / 1000).toFixed(0);
        console.log(`[render] ${pct}% (${renderedFrames}) elapsed=${elapsed}s`);
      }
    },
  });

  console.log(
    `[render] DONE -> ${outPath} in ${((Date.now() - t0) / 1000).toFixed(1)}s`
  );
} catch (err) {
  console.error('[render] FAILED:', err?.stack || err);
  if (err?.logs) {
    for (const l of err.logs.slice(-30)) {
      console.error('[render:log]', l?.text || JSON.stringify(l));
    }
  }
  process.exit(1);
}
