import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outPath = path.resolve(__dirname, '../public/audio/soundtrack-v4.wav');
const SR = 48000;
const DUR = 90.0;
const N = Math.round(SR * DUR);
const L = new Float32Array(N);
const R = new Float32Array(N);

function midi(m) {
  return 440 * Math.pow(2, (m - 69) / 12);
}

function addTone(t0, dur, freq, gain, pan = 0, attack = 0.01, release = 0.25, harmonics = [1, 0.35, 0.12]) {
  const start = Math.max(0, Math.floor(t0 * SR));
  const end = Math.min(N, Math.floor((t0 + dur + release) * SR));
  const gl = gain * Math.cos(((pan + 1) * Math.PI) / 4);
  const gr = gain * Math.sin(((pan + 1) * Math.PI) / 4);
  for (let i = start; i < end; i++) {
    const t = (i - start) / SR;
    let env = 1;
    if (t < attack) env = t / Math.max(attack, 1e-4);
    else if (t > dur) env = Math.exp(-(t - dur) / Math.max(release * 0.35, 0.02));
    env *= Math.min(1, (t - dur) < 0 ? 1 : 1);
    const relT = t - dur;
    const fade = relT > 0 ? Math.exp(-relT / (release * 0.4)) : 1;
    let s = 0;
    for (let h = 0; h < harmonics.length; h++) {
      s += harmonics[h] * Math.sin(2 * Math.PI * freq * (h + 1) * t);
    }
    const v = s * env * fade;
    L[i] += v * gl;
    R[i] += v * gr;
  }
}

// Pad chord block with warm stereo detune and slow swell
function addPad(t0, dur, notes, gain = 0.055) {
  for (let n = 0; n < notes.length; n++) {
    const f = midi(notes[n]);
    const start = Math.floor(t0 * SR);
    const end = Math.min(N, Math.floor((t0 + dur + 1.8) * SR));
    for (let i = start; i < end; i++) {
      const t = (i - start) / SR;
      const a = Math.min(1, t / 1.4);
      const rel = t > dur ? Math.exp(-(t - dur) / 0.85) : 1;
      const lfo = 1 + 0.08 * Math.sin(2 * Math.PI * (0.18 + n * 0.03) * t);
      const sL = Math.sin(2 * Math.PI * f * 0.9985 * t) + 0.28 * Math.sin(2 * Math.PI * f * 2 * t);
      const sR = Math.sin(2 * Math.PI * f * 1.0015 * t) + 0.28 * Math.sin(2 * Math.PI * f * 2.003 * t);
      L[i] += sL * gain * a * rel * lfo * 0.5;
      R[i] += sR * gain * a * rel * lfo * 0.5;
    }
  }
}

// Soft percussion
let seed = 1234567;
function rnd() {
  seed = (seed * 1664525 + 1013904223) >>> 0;
  return (seed / 4294967296) * 2 - 1;
}

function addKick(t0, gain = 0.14) {
  const start = Math.floor(t0 * SR);
  const len = Math.floor(0.32 * SR);
  for (let i = 0; i < len && start + i < N; i++) {
    const t = i / SR;
    const f = 52 + 95 * Math.exp(-t * 32);
    const env = Math.exp(-t * 11);
    const s = Math.sin(2 * Math.PI * f * t) * env * gain;
    L[start + i] += s;
    R[start + i] += s;
  }
}

function addHat(t0, gain = 0.018) {
  const start = Math.floor(t0 * SR);
  const len = Math.floor(0.06 * SR);
  let prev = 0;
  for (let i = 0; i < len && start + i < N; i++) {
    const t = i / SR;
    const n = rnd();
    const hp = n - prev;
    prev = n;
    const s = hp * Math.exp(-t * 65) * gain;
    L[start + i] += s * 0.8;
    R[start + i] += s * 1.1;
  }
}

function addChime(t0, notes, gain = 0.08, spacing = 0.085) {
  notes.forEach((n, idx) => {
    addTone(t0 + idx * spacing, 0.5, midi(n), gain, (idx % 2 === 0 ? -0.2 : 0.2), 0.008, 1.1, [1, 0.22, 0.08]);
  });
}

function addClick(t0, pitch = 1800, gain = 0.09) {
  addTone(t0, 0.03, pitch, gain, 0.15, 0.002, 0.04, [1, 0.5]);
  addTone(t0 + 0.07, 0.12, pitch * 0.66, gain * 0.7, 0.15, 0.004, 0.18, [1, 0.3]);
}

function addWhoosh(t0, dur = 0.55, gain = 0.06) {
  const start = Math.max(0, Math.floor((t0 - dur * 0.35) * SR));
  const len = Math.floor(dur * SR);
  let lp = 0;
  for (let i = 0; i < len && start + i < N; i++) {
    const p = i / len;
    const env = Math.sin(Math.PI * p) ** 2;
    const alpha = 0.04 + 0.25 * Math.sin(Math.PI * p);
    lp += alpha * (rnd() - lp);
    const s = lp * env * gain;
    L[start + i] += s * (1 - 0.4 * p);
    R[start + i] += s * (0.6 + 0.4 * p);
  }
}

// 8 chapter chord beds (seconds)
const chapters = [
  {start: 0, end: 8, chord: [48, 55, 60, 64, 67]},    // Cmaj9 开场
  {start: 8, end: 20, chord: [45, 52, 57, 60, 64]},    // Am9 语音唤醒
  {start: 20, end: 31, chord: [41, 48, 53, 57, 60]},   // Fmaj7 Plan 会签
  {start: 31, end: 45, chord: [43, 50, 55, 59, 62]},   // G6 安全审批
  {start: 45, end: 55, chord: [38, 45, 50, 53, 57]},   // Dm9 自主提案
  {start: 55, end: 66, chord: [40, 47, 52, 55, 59]},   // Em7 多 Agent 执行
  {start: 66, end: 79, chord: [41, 48, 53, 57, 60]},   // Fmaj7 定时简报交付
  {start: 79, end: 90, chord: [48, 55, 60, 64, 67]},   // Cmaj9 记忆与陪伴收束
];
for (const c of chapters) {
  addPad(c.start, c.end - c.start - 0.15, c.chord, 0.042);
}

// Gentle rhythmic bed: start after intro at 8s, stop softening at 86s
const beat = 60 / 104; // 104 BPM
for (let t = 8; t < 86.5; t += beat) {
  const isDown = Math.round((t - 8) / beat) % 4 === 0;
  addKick(t, isDown ? 0.11 : 0.06);
  addHat(t + beat * 0.5, 0.015);
  addHat(t, 0.01);
}

// Intro shimmer arpeggio
[60, 64, 67, 71, 72, 76].forEach((n, i) => addTone(0.4 + i * 0.32, 0.9, midi(n), 0.045, -0.3 + i * 0.12, 0.02, 1.2));

// Scene transition whooshes
for (const t of [8, 20, 31, 45, 55, 66, 79, 87.5]) {
  addWhoosh(t, 0.65, 0.075);
}

// SFX aligned with story beats
addChime(8.7, [79, 84], 0.08, 0.12); // 唤醒「你好沃博特」双音
for (let i = 0; i < 14; i++) addClick(16.05 + i * 0.11, 1500 + (i % 3) * 180, 0.032); // 指令落入输入框敲击
addClick(26.5, 1850, 0.1); // Ch2 确认执行点击
addChime(26.62, [76, 79, 84], 0.055, 0.05);

addClick(35.2, 1900, 0.1); // Ch3 内联允许一次
addChime(35.3, [76, 83], 0.05, 0.05);
addClick(39.2, 1900, 0.1); // Ch3 全局允许一次
addChime(39.3, [79, 84], 0.05, 0.05);

addClick(48.8, 1400, 0.12); // Ch4 提案「批准」盖章
addChime(48.95, [72, 76, 79], 0.055, 0.06);

addChime(61.8, [72, 76, 79, 84], 0.05, 0.07); // Ch5 执行步骤全部跑通
addChime(70.9, [67, 72, 76, 79], 0.06, 0.07); // Ch6 简报生成
addChime(75.6, [76, 79, 83, 86], 0.055, 0.06); // Ch6 DayMind / Kwey 联动
addChime(84.1, [72, 76, 79, 84], 0.065, 0.08); // Ch7 桌宠气泡交付
addChime(87.6, [60, 64, 67, 72, 76], 0.07, 0.09); // 收尾品牌和弦

// Simple stereo cross-feedback echo for space
const delay = Math.floor(0.19 * SR);
for (let i = delay; i < N; i++) {
  L[i] += R[i - delay] * 0.14;
  R[i] += L[i - delay] * 0.14;
}

// Gentle fade out last 2.2s + soft limiter
const fadeStart = N - Math.floor(2.2 * SR);
for (let i = 0; i < N; i++) {
  const f = i > fadeStart ? (N - i) / (N - fadeStart) : 1;
  const fadeIn = i < SR * 0.4 ? i / (SR * 0.4) : 1;
  const k = f * fadeIn;
  L[i] = Math.tanh(L[i] * 1.35) * 0.85 * k;
  R[i] = Math.tanh(R[i] * 1.35) * 0.85 * k;
}

// Write WAV 16-bit stereo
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
for (let i = 0; i < N; i++) {
  const l = Math.max(-32767, Math.min(32767, Math.round(L[i] * 32767)));
  const r = Math.max(-32767, Math.min(32767, Math.round(R[i] * 32767)));
  buf.writeInt16LE(l, 44 + i * 4);
  buf.writeInt16LE(r, 46 + i * 4);
}
fs.mkdirSync(path.dirname(outPath), {recursive: true});
fs.writeFileSync(outPath, buf);
console.log(`[audio-v4] written ${outPath} (${(buf.length / 1024 / 1024).toFixed(2)} MB, ${DUR}s, ${SR}Hz stereo)`);
