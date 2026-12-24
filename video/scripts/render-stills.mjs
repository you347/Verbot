import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderStill, selectComposition} from '@remotion/renderer';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const browserExecutable = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

const outDir = path.join(root, 'out');
fs.mkdirSync(outDir, {recursive: true});

const t0 = Date.now();
console.log('[stills] Bundling...');
const serveUrl = await bundle({
  entryPoint: path.join(root, 'src/index.ts'),
  publicDir: path.join(root, 'public'),
});
console.log(`[stills] Bundle done in ${((Date.now() - t0) / 1000).toFixed(1)}s`);

const comp = await selectComposition({
  serveUrl,
  id: 'VerbotLaunch4K',
  browserExecutable,
});

const stills = [
  {frame: 115, name: 'still-01-hook.png'},
  {frame: 460, name: 'still-02-capture.png'},
  {frame: 548, name: 'still-03-silence.png'},
  {frame: 735, name: 'still-04-done.png'},
];

for (const s of stills) {
  const st = Date.now();
  await renderStill({
    composition: comp,
    serveUrl,
    output: path.join(outDir, s.name),
    frame: s.frame,
    imageFormat: 'png',
    browserExecutable,
    chromiumOptions: {gl: 'angle'},
  });
  console.log(`[stills] ${s.name} rendered in ${((Date.now() - st) / 1000).toFixed(1)}s`);
}
console.log('[stills] All done.');
