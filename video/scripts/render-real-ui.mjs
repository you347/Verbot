import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

// 让 Remotion 临时帧目录落在工程内，避免系统 %TEMP% 的 ACL / 共享内存捕获限制
const tmpDir = path.join(root, '.tmp');
fs.mkdirSync(tmpDir, {recursive: true});
process.env.TEMP = tmpDir;
process.env.TMP = tmpDir;

const {bundle} = await import('@remotion/bundler');
const {renderMedia, renderStill, selectComposition} = await import('@remotion/renderer');

const args = process.argv.slice(2);
const isStills = args.includes('--stills');
const is1080 = args.includes('--1080');

const serveUrl = await bundle({
  entryPoint: path.join(root, 'src/index.ts'),
  publicDir: path.join(root, 'public'),
});

const compId = 'VerbotRealUI4K';
const comp = await selectComposition({
  serveUrl,
  id: compId,
  browserExecutable,
});

if (isStills) {
  const outDir = path.join(root, 'out', 'real-ui-stills');
  fs.mkdirSync(outDir, {recursive: true});
  const stills = [
    {name: '01-hook', frame: 110},
    {name: '02-brief-typing', frame: 420},
    {name: '03-task-process', frame: 680},
    {name: '04-voice-wake-listen', frame: 880},
    {name: '05-voice-reply-filled', frame: 1050},
    {name: '06-needs-me', frame: 1260},
    {name: '07-autonomy-approve', frame: 1390},
    {name: '08-schedules', frame: 1535},
    {name: '09-reports', frame: 1685},
    {name: '10-memory-metrics', frame: 1840},
    {name: '11-memory-review', frame: 1930},
    {name: '12-finale', frame: 2090},
  ];
  for (const st of stills) {
    const out = path.join(outDir, `${st.name}.png`);
    await renderStill({
      composition: comp,
      serveUrl,
      frame: st.frame,
      output: out,
      imageFormat: 'png',
      browserExecutable,
      chromiumOptions: {gl: 'angle'},
    });
    console.log(`[still] ${st.name} (frame ${st.frame}) -> ${out}`);
  }
  process.exit(0);
}

const outDir = path.join(root, 'out');
fs.mkdirSync(outDir, {recursive: true});
const outName = is1080 ? 'verbot-real-ui-1080p.mp4' : 'verbot-real-ui-4k.mp4';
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
  scale: is1080 ? 0.5 : 1,
  outputLocation: outPath,
  browserExecutable,
  chromiumOptions: {gl: 'angle'},
  // 关闭 Remotion 实验性并行编码与共享内存捕获，走稳定的逐帧截图 + 串行拼接编码链路
  disallowParallelEncoding: true,
  disableSharedMemoryCapture: true,
  concurrency: is1080 ? 8 : 8,
  timeoutInMilliseconds: 180000,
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
process.exit(0);
