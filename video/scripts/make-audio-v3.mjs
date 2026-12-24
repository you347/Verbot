// 为 27.0s 真实界面产品片合成纯本地立体声配乐与交互动效音效（无外部音频依赖）
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.resolve(__dirname, '../public/audio');
fs.mkdirSync(outDir, {recursive: true});
const outPath = path.join(outDir, 'soundtrack-v3.wav');

const SR = 48000;
const DUR = 27.0;
const N = Math.floor(SR * DUR);
const left = new Float32Array(N);
const right = new Float32Array(N);

let seed = 20261223;
const rand = () => {
  seed = (seed * 1664525 + 1013904223) >>> 0;
  return (seed / 4294967296) * 2 - 1;
};
const addStereo = (idx, l, r) => {
  if (idx >= 0 && idx < N) {left[idx] += l; right[idx] += r;}
};

function chime(timeSec, freq, amp = 0.11, dur = 1.6, pan = 0) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  const gl = Math.cos(((pan + 1) * Math.PI) / 4);
  const gr = Math.sin(((pan + 1) * Math.PI) / 4);
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const env = Math.min(1, t / 0.012) * Math.exp(-t * 3.4);
    const v = (Math.sin(2 * Math.PI * freq * t) + 0.32 * Math.sin(2 * Math.PI * freq * 2.01 * t) * Math.exp(-t * 5) + 0.12 * Math.sin(2 * Math.PI * freq * 3.98 * t) * Math.exp(-t * 9)) * env * amp;
    addStereo(start + i, v * gl, v * gr);
  }
}

function clickSfx(timeSec, amp = 0.22) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(0.09 * SR);
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const env = Math.exp(-t * 75);
    const v = (Math.sin(2 * Math.PI * 1350 * t) * 0.7 + rand() * 0.3) * env * amp;
    addStereo(start + i, v * 0.707, v * 0.707);
  }
}

function confirmDing(timeSec) {
  chime(timeSec, 1046.5, 0.12, 1.2, -0.15);
  chime(timeSec + 0.085, 1567.98, 0.11, 1.5, 0.15);
}

function whoosh(timeSec, amp = 0.055) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(0.55 * SR);
  let lp = 0;
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const k = t / 0.55;
    const cutoff = 0.03 + 0.22 * Math.sin(k * Math.PI);
    lp += cutoff * (rand() - lp);
    const env = Math.sin(k * Math.PI) * (1 - k * 0.4);
    addStereo(start + i, lp * env * amp, lp * env * amp * (1 - 0.25 * k));
  }
}

// 柔和和弦铺底（Cmaj9 - Fmaj7 - G6 - Am9 循环）+ 低频心跳脉冲
const chords = [
  [130.81, 196.0, 246.94, 293.66, 329.63],
  [174.61, 220.0, 261.63, 329.63],
  [196.0, 246.94, 293.66, 329.63],
  [220.0, 261.63, 329.63, 392.0, 493.88],
];
const CHORD_LEN = 4.4;
for (let c = 0; c * CHORD_LEN < DUR; c++) {
  const notes = chords[c % chords.length];
  const t0 = c * CHORD_LEN;
  const start = Math.floor(t0 * SR);
  const len = Math.min(N - start, Math.floor((CHORD_LEN + 1.2) * SR));
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const attack = Math.min(1, t / 1.1);
    const release = Math.min(1, Math.max(0, (len / SR - t) / 1.2));
    const env = attack * release * 0.032;
    let l = 0, r = 0;
    notes.forEach((f, idx) => {
      const det = 1 + (idx - 2) * 0.0012;
      const ph = idx * 1.3 + c * 0.7;
      const s = Math.sin(2 * Math.PI * f * det * t + ph) + 0.18 * Math.sin(2 * Math.PI * f * 2 * t);
      const p = (idx / (notes.length - 1)) * 1.2 - 0.6;
      l += s * Math.cos(((p + 1) * Math.PI) / 4);
      r += s * Math.sin(((p + 1) * Math.PI) / 4);
    });
    addStereo(start + i, l * env, r * env);
  }
}

// 每 0.5s 的轻木质节拍点
for (let t = 0.5; t < DUR - 1.2; t += 0.5) {
  const barAccent = Math.round(t * 2) % 8 === 0;
  chime(t, barAccent ? 523.25 : 392.0, barAccent ? 0.028 : 0.016, 0.5, ((Math.round(t * 2) % 4) - 1.5) * 0.25);
}

// 与画面严格对齐的音效点
// S1 唤醒提示音
chime(0.45, 880, 0.13, 1.2, -0.1);
chime(0.56, 1318.5, 0.13, 1.5, 0.1);
// S2 计划确认：点击确认执行（local f205）
clickSfx(469 / 60);
confirmDing(469 / 60 + 0.03);
// S3A 内联审批点击（local f112 -> global 652）
clickSfx(652 / 60);
confirmDing(652 / 60 + 0.03);
// S3B 全局许可点击（local f258 -> global 798）
clickSfx(798 / 60);
confirmDing(798 / 60 + 0.03);
// S4 里程碑逐项达成
for (const f of [30, 92, 160]) chime((852 + f) / 60, 1174.66, 0.06, 0.9, 0.2);
// S5 开场和弦 + 文件卡点击（local f135 -> global 1239）
chime(18.4, 1046.5, 0.09, 2.0, -0.2);
chime(18.48, 1318.5, 0.09, 2.0, 0.2);
clickSfx(1239 / 60);
confirmDing(1239 / 60 + 0.03);
// S6 收尾温暖和弦
[523.25, 659.25, 783.99, 1046.5].forEach((f, i) => chime(23.45 + i * 0.09, f, 0.095, 2.8, (i - 1.5) * 0.3));

// 场景切换气流
for (const t of [4.4, 9.0, 14.2, 18.4, 23.4]) whoosh(t - 0.18);

// 淡入淡出与软限幅
const fadeIn = 0.4 * SR;
const fadeOut = 1.2 * SR;
for (let i = 0; i < N; i++) {
  let g = 1;
  if (i < fadeIn) g = i / fadeIn;
  if (i > N - fadeOut) g = Math.min(g, (N - i) / fadeOut);
  left[i] = Math.tanh(left[i] * 1.25 * g) * 0.85;
  right[i] = Math.tanh(right[i] * 1.25 * g) * 0.85;
}

const dataBytes = N * 4;
const buf = Buffer.alloc(44 + dataBytes);
buf.write('RIFF', 0);
buf.writeUInt32LE(36 + dataBytes, 4);
buf.write('WAVE', 8);
buf.write('fmt ', 12);
buf.writeUInt32LE(16, 16);
buf.writeUInt16LE(1, 20);
buf.writeUInt16LE(2, 22);
buf.writeUInt32LE(SR, 24);
buf.writeUInt32LE(SR * 4, 28);
buf.writeUInt16LE(4, 32);
buf.writeUInt16LE(16, 34);
buf.write('data', 36);
buf.writeUInt32LE(dataBytes, 40);
let off = 44;
for (let i = 0; i < N; i++) {
  buf.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(left[i] * 32767))), off);
  buf.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(right[i] * 32767))), off + 2);
  off += 4;
}
fs.writeFileSync(outPath, buf);
console.log('Wrote', outPath, (buf.length / 1024 / 1024).toFixed(2), 'MB');
