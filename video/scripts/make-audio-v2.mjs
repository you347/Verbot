// 纯本地合成 36s 立体声 48kHz 配乐与音效（用于真实界面版宣传片，无任何外部音频依赖）
// 与 src/realUi.ts 中 CHAPTERS 节拍严格对齐
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.resolve(__dirname, '../public/audio');
fs.mkdirSync(outDir, {recursive: true});
const outPath = path.join(outDir, 'soundtrack-v2.wav');

const SR = 48000;
const DUR = 36.0;
const N = Math.floor(SR * DUR);
const left = new Float32Array(N);
const right = new Float32Array(N);

let seed = 987654321;
const rand = () => {
  seed = (seed * 1664525 + 1013904223) >>> 0;
  return (seed / 4294967296) * 2 - 1;
};

const addStereo = (idx, l, r) => {
  if (idx >= 0 && idx < N) {
    left[idx] += l;
    right[idx] += r;
  }
};

function chime(timeSec, freq, amp = 0.11, dur = 1.8, pan = 0) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  const gl = Math.cos(((pan + 1) * Math.PI) / 4);
  const gr = Math.sin(((pan + 1) * Math.PI) / 4);
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const attack = Math.min(1, t / 0.006);
    const env = attack * Math.exp(-t * (3.0 / dur));
    const partials =
      Math.sin(2 * Math.PI * freq * t) * 0.78 +
      Math.sin(2 * Math.PI * freq * 2 * t) * 0.16 * Math.exp(-t * 3.5) +
      Math.sin(2 * Math.PI * freq * 3.01 * t) * 0.06 * Math.exp(-t * 6);
    addStereo(start + i, partials * env * amp * gl, partials * env * amp * gr);
  }
}

function thump(timeSec, f0, f1, amp, dur) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  let phase = 0;
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const u = t / dur;
    const f = f1 + (f0 - f1) * Math.exp(-t * 14);
    phase += (2 * Math.PI * f) / SR;
    const env = Math.min(1, t / 0.004) * Math.exp(-u * 4.5);
    const s = Math.sin(phase) * env * amp;
    addStereo(start + i, s, s);
  }
}

function whoosh(timeSec, dur, amp, fStart, fEnd, panFrom = -0.4, panTo = 0.4) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  let lp1 = 0;
  let lp2 = 0;
  for (let i = 0; i < len; i++) {
    const u = i / len;
    const f = fStart + (fEnd - fStart) * u;
    const alpha = 1 - Math.exp((-2 * Math.PI * f) / SR);
    const x = rand();
    lp1 += alpha * (x - lp1);
    lp2 += alpha * (lp1 - lp2);
    const env = Math.sin(Math.PI * u) ** 2;
    const s = lp2 * 3.6 * env * amp;
    const pan = panFrom + (panTo - panFrom) * u;
    const gl = Math.cos(((pan + 1) * Math.PI) / 4);
    const gr = Math.sin(((pan + 1) * Math.PI) / 4);
    addStereo(start + i, s * gl, s * gr);
  }
}

function pad(timeSec, dur, freqs, amp) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  freqs.forEach((f, fi) => {
    let lp = 0;
    const cutoff = 1250 + fi * 260;
    const alpha = 1 - Math.exp((-2 * Math.PI * cutoff) / SR);
    const pan = (fi % 2 === 0 ? -1 : 1) * (0.16 + fi * 0.07);
    const gl = Math.cos(((pan + 1) * Math.PI) / 4);
    const gr = Math.sin(((pan + 1) * Math.PI) / 4);
    for (let i = 0; i < len; i++) {
      const t = i / SR;
      const env = Math.min(1, t / 0.85) * Math.min(1, (dur - t) / 1.0) * (0.9 + 0.1 * Math.sin(t * 2.1 + fi));
      const sig =
        Math.sin(2 * Math.PI * f * t) * 0.62 +
        Math.sin(2 * Math.PI * f * 1.003 * t + 0.4) * 0.34 +
        Math.sin(2 * Math.PI * f * 2 * t) * 0.1;
      lp += alpha * (sig - lp);
      addStereo(start + i, lp * env * amp * gl, lp * env * amp * gr);
    }
  });
}

// 明亮 Lydian / 大调九和弦进行（每 ~4.7s 换和弦，共 8 段覆盖 36s）
const chords = [
  [146.83, 220.0, 277.18, 369.99, 659.25],   // Dmaj9 (0s)
  [196.0, 246.94, 293.66, 369.99, 493.88],   // Gmaj7 (4.4s)
  [164.81, 246.94, 293.66, 369.99, 493.88],  // Em9 (8.8s)
  [110.0, 164.81, 220.0, 277.18, 329.63],    // Aadd9 (13.2s)
  [196.0, 246.94, 293.66, 369.99, 587.33],   // Gmaj7#11 (17.6s)
  [164.81, 246.94, 329.63, 392.0, 493.88],   // Em9 (22.0s)
  [110.0, 164.81, 246.94, 277.18, 392.0],    // A7sus (26.4s)
  [146.83, 220.0, 293.66, 369.99, 554.37],   // Dmaj9 收尾 (30.8s)
];
chords.forEach((c, i) => pad(i * 4.4, 5.3, c, 0.03));

// 律动（片头 3.1s 后进入，114 BPM）
const beat = 60 / 114;
for (let b = 3.1; b < 35.0; b += beat) {
  const step = Math.round((b - 3.1) / beat);
  const isDown = step % 4 === 0;
  thump(b, isDown ? 108 : 90, 44, isDown ? 0.14 : 0.075, 0.26);
  if (step % 2 === 1) whoosh(b, 0.05, 0.016, 6800, 9200, 0.25, -0.25);
}

// 片头 3 音品牌动机
[587.33, 739.99, 880.0].forEach((f, i) => chime(0.28 + i * 0.2, f, 0.1, 1.8, (i - 1) * 0.25));
thump(0.25, 100, 40, 0.2, 0.7);

// 章节切换 whoosh + 轻钟声（对应 realUi.ts CHAPTERS：0, 200, 480, 760, 1100, 1440, 1740, 1980 帧 @60fps）
const cuts = [200, 480, 760, 1100, 1440, 1740, 1980].map((f) => f / 60);
const cutNotes = [659.25, 739.99, 880.0, 987.77, 880.0, 739.99, 587.33];
cuts.forEach((t, i) => {
  whoosh(Math.max(0, t - 0.28), 0.62, 0.26, 300, 2600, i % 2 ? -0.5 : 0.5, i % 2 ? 0.5 : -0.5);
  thump(t, 96, 42, 0.15, 0.4);
  chime(t + 0.05, cutNotes[i], 0.085, 1.6, (i % 3 - 1) * 0.3);
});

// Ch3 语音章节：「你好沃博特」唤醒确认 Earcon（G5 -> C6）与回应和弦
const wakeT = 760 / 60;
chime(wakeT + 0.65, 783.99, 0.13, 1.2, -0.12);
chime(wakeT + 0.78, 1046.5, 0.15, 1.8, 0.12);
[523.25, 659.25, 783.99].forEach((f, i) => chime(wakeT + 2.7 + i * 0.08, f, 0.09, 2.0, (i - 1) * 0.3));

// Ch4 批准提案清脆双音
chime(1100 / 60 + 3.3, 783.99, 0.11, 1.0, -0.2);
chime(1100 / 60 + 3.42, 1174.66, 0.11, 1.6, 0.2);

// 终章品牌上行琶音
[587.33, 739.99, 880.0, 1174.66, 1479.98].forEach((f, i) =>
  chime(1980 / 60 + 0.18 + i * 0.075, f, 0.1 - i * 0.008, 2.8, (i - 2) * 0.2)
);

// 混响 + 归一化 + WAV 写入
const taps = [
  {d: 0.071, g: 0.24}, {d: 0.113, g: 0.2}, {d: 0.173, g: 0.16}, {d: 0.241, g: 0.12}, {d: 0.337, g: 0.09},
];
const revL = new Float32Array(N);
const revR = new Float32Array(N);
for (const tap of taps) {
  const off = Math.floor(tap.d * SR);
  for (let i = off; i < N; i++) {
    revL[i] += right[i - off] * tap.g;
    revR[i] += left[i - off] * tap.g;
  }
}

let peak = 0;
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const mf = Math.min(1, t / 0.08) * Math.min(1, (DUR - t) / 0.9);
  peak = Math.max(peak, Math.abs((left[i] + revL[i]) * mf), Math.abs((right[i] + revR[i]) * mf));
}
const gain = 0.78 / (peak || 1);
const buf = Buffer.alloc(44 + N * 4);
buf.write('RIFF', 0);
buf.writeUInt32LE(36 + N * 4, 4);
buf.write('WAVE', 8);
buf.write('fmt ', 12);
buf.writeUInt32LE(16, 16);
buf.writeUInt16LE(1, 20);
buf.writeUInt16LE(2, 22);
buf.writeUInt32LE(SR, 24);
buf.writeUInt32LE(SR * 4, 28);
buf.writeUInt16LE(32, 32);
buf.writeUInt16LE(16, 34);
buf.write('data', 36);
buf.writeUInt32LE(N * 4, 40);
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const mf = Math.min(1, t / 0.08) * Math.min(1, (DUR - t) / 0.9);
  const outL = Math.max(-1, Math.min(1, (left[i] + revL[i]) * mf * gain));
  const outR = Math.max(-1, Math.min(1, (right[i] + revR[i]) * mf * gain));
  buf.writeInt16LE(Math.round(outL * 32767), 44 + i * 4);
  buf.writeInt16LE(Math.round(outR * 32767), 44 + i * 4 + 2);
}
fs.writeFileSync(outPath, buf);
console.log(`Soundtrack v2 written: ${outPath} (${(buf.length / 1024 / 1024).toFixed(2)} MB)`);
