import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderMedia, renderStill, selectComposition} from '@remotion/renderer';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

// Windows 下 ffmpeg 写系统 %TEMP% 会被拒，统一重定向到工程内 .tmp
const tmpDir = path.join(root, '.tmp');
fs.mkdirSync(tmpDir, {recursive: true});
process.env.TEMP = tmpDir;
process.env.TMP = tmpDir;
process.env.TMPDIR = tmpDir;

const args = process.argv.slice(2);
const compositionId = args.includes('--1080') ? 'VerbotVoiceAgent1080' : 'VerbotVoiceAgent4K';
const outDir = path.join(root, 'out');
fs.mkdirSync(outDir, {recursive: true});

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

if (args.includes('--stills')) {
  const stillDir = path.join(outDir, 'v3-stills');
  fs.mkdirSync(stillDir, {recursive: true});
  const frames = [
    [210, '01-voice'],
    [468, '02-plan'],
    [630, '03a-inline-approval'],
    [780, '03b-global-permission'],
    [1000, '04-sandbox-exec'],
    [1260, '05-delivery-ecosystem'],
    [1560, '06-desktop-pet'],
  ];
  for (const [f, name] of frames) {
    const outPath = path.join(stillDir, `${name}.png`);
    await renderStill({
      composition: comp,
      serveUrl,
      output: outPath,
      frame: f,
      imageFormat: 'png',
      browserExecutable,
      chromiumOptions: {gl: 'angle'},
      timeoutInMilliseconds: 120000,
    });
    console.log(`[still] frame=${f} -> ${outPath}`);
  }
  process.exit(0);
}

let outName = compositionId === 'VerbotVoiceAgent1080'
  ? 'verbot-voice-agent-1080p.mp4'
  : 'verbot-voice-agent-4k.mp4';
let frameRange = null;
const rangeIdx = args.indexOf('--range');
if (rangeIdx !== -1 && args[rangeIdx + 1]) {
  const [s, e] = args[rangeIdx + 1].split('-').map((x) => Number(x));
  frameRange = [s, e];
  outName = outName.replace('.mp4', `-part-${s}-${e}.mp4`);
}
const concurrencyArg = args.indexOf('--concurrency');
const concurrency = concurrencyArg !== -1 && args[concurrencyArg + 1] ? Number(args[concurrencyArg + 1]) : 6;
const outPath = path.join(outDir, outName);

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
  frameRange,
  disallowParallelEncoding: true,
  disableSharedMemoryCapture: true,
  chromiumOptions: {gl: 'angle', disableWebSecurity: false},
  concurrency,
  logLevel: args.includes('--verbose') ? 'verbose' : 'info',
  timeoutInMilliseconds: 240000,
  onProgress: ({progress, renderedFrames}) => {
    const pct = Math.floor(progress * 100);
    if (pct >= lastLoggedPct + 5) {
      lastLoggedPct = pct;
      const elapsed = ((Date.now() - t0) / 1000).toFixed(0);
      console.log(`[render] ${pct}% (${renderedFrames}/${comp.durationInFrames}) elapsed=${elapsed}s`);
    }
  },
});
console.log(`[render] DONE -> ${outPath} in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
