// 纯本地合成 14s 立体声 48kHz 配乐与音效（无任何外部音频依赖）
// 节拍点与 src/theme.ts 的 TIMING 严格对齐
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.resolve(__dirname, '../public/audio');
fs.mkdirSync(outDir, {recursive: true});
const outPath = path.join(outDir, 'soundtrack.wav');

const SR = 48000;
const DUR = 14.0;
const N = Math.floor(SR * DUR);
const left = new Float32Array(N);
const right = new Float32Array(N);

// 确定性随机（白噪声）
let seed = 1234567;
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

// 钟琴/正弦合成音（带泛音衰减 + 声像）
function chime(timeSec, freq, amp = 0.12, dur = 1.8, pan = 0) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  const gl = Math.cos(((pan + 1) * Math.PI) / 4);
  const gr = Math.sin(((pan + 1) * Math.PI) / 4);
  for (let i = 0; i < len; i++) {
    const t = i / SR;
    const attack = Math.min(1, t / 0.006);
    const env = attack * Math.exp(-t * (3.2 / dur));
    const partials =
      Math.sin(2 * Math.PI * freq * t) * 0.78 +
      Math.sin(2 * Math.PI * freq * 2 * t) * 0.16 * Math.exp(-t * 3.5) +
      Math.sin(2 * Math.PI * freq * 3.01 * t) * 0.06 * Math.exp(-t * 6);
    addStereo(start + i, partials * env * amp * gl, partials * env * amp * gr);
  }
}

// 低频冲击（kick / drop）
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

// 滤波噪声 Whoosh（带中心频率扫频的谐振近似）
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
    const s = lp2 * 4.0 * env * amp;
    const pan = panFrom + (panTo - panFrom) * u;
    const gl = Math.cos(((pan + 1) * Math.PI) / 4);
    const gr = Math.sin(((pan + 1) * Math.PI) / 4);
    addStereo(start + i, s * gl, s * gr);
  }
}

// 1) 温暖和弦 Pad（D minor -> Bb major -> F major 的 Google 式明亮进行）
function pad(timeSec, dur, freqs, amp) {
  const start = Math.floor(timeSec * SR);
  const len = Math.floor(dur * SR);
  freqs.forEach((f, fi) => {
    let lp = 0;
    const cutoff = 1100 + fi * 240;
    const alpha = 1 - Math.exp((-2 * Math.PI * cutoff) / SR);
    const pan = (fi % 2 === 0 ? -1 : 1) * (0.18 + fi * 0.08);
    const gl = Math.cos(((pan + 1) * Math.PI) / 4);
    const gr = Math.sin(((pan + 1) * Math.PI) / 4);
    for (let i = 0; i < len; i++) {
      const t = i / SR;
      const env =
        Math.min(1, t / 0.9) * Math.min(1, (dur - t) / 1.0) *
        (0.92 + 0.08 * Math.sin(t * 2.4 + fi));
      // 轻微失谐双振荡器增加宽度
      const sig =
        Math.sin(2 * Math.PI * f * t) * 0.65 +
        Math.sin(2 * Math.PI * f * 1.0035 * t + 0.4) * 0.35 +
        Math.sin(2 * Math.PI * f * 2 * t) * 0.12;
      lp += alpha * (sig - lp);
      addStereo(start + i, lp * env * amp * gl, lp * env * amp * gr);
    }
  });
}

pad(0.0, 5.3, [146.83, 220.0, 293.66, 349.23, 523.25], 0.032); // Dm
pad(4.7, 5.4, [116.54, 174.61, 233.08, 293.66, 440.0], 0.034); // Bbmaj7
pad(9.6, 4.4, [87.31, 130.81, 174.61, 261.63, 349.23, 523.25], 0.034); // F

// 2) 节拍律动（5.0s 起进入，110 BPM ≈ 0.545s）
const beat = 60 / 110;
for (let b = 5.0; b < 13.3; b += beat) {
  const barStep = Math.round((b - 5.0) / beat);
  const isDown = barStep % 4 === 0;
  thump(b, isDown ? 105 : 88, 44, isDown ? 0.15 : 0.08, 0.28);
  // 反拍轻 hi-hat
  whoosh(b + beat / 2, 0.055, 0.022, 6500, 9000, 0.3, -0.3);
}

// 3) 片头唤醒音效（5 音节冲击 + 品牌 Earcon 五声音阶动机）
const sylls = [0.58, 0.82, 1.1, 1.32, 1.54];
const pentatonic = [523.25, 587.33, 659.25, 783.99, 880.0]; // C D E G A
sylls.forEach((s, i) => {
  chime(s, pentatonic[i], 0.075, 1.4, (i - 2) * 0.22);
  whoosh(s - 0.06, 0.42, 0.16, 300 + i * 90, 1200 + i * 180, -0.5 + i * 0.25, 0.4 - i * 0.2);
});
thump(0.55, 95, 38, 0.2, 0.6);

// 4) 大转场（4.55s -> 5.6s）：上升气流 + 低频重击 + 唤醒确认双音
whoosh(4.45, 1.35, 0.5, 220, 3400, -0.6, 0.6);
thump(5.35, 115, 40, 0.22, 0.65);
// 唤醒确认 Earcon：G5 -> C6 上行双音（干净、像真实语音助手）
chime(5.4, 783.99, 0.12, 1.1, -0.15);
chime(5.53, 1046.5, 0.14, 1.6, 0.15);

// 5) 卡片落位、要点弹入音效
thump(5.85, 90, 42, 0.12, 0.35);
chime(6.6, 587.33, 0.085, 1.0, -0.5); // 要点 1 (D5)
chime(6.95, 659.25, 0.085, 1.0, -0.35); // 要点 2 (E5)
chime(7.3, 783.99, 0.085, 1.1, -0.2); // 要点 3 (G5)

// 6) 转写打字轻触音（极轻，避免刺耳）
for (let t = 6.3; t < 8.5; t += 0.13) {
  chime(t, 1800 + rand() * 400, 0.012, 0.09, (rand() * 0.3));
}

// 7) 收口与执行完成和弦琶音
thump(9.55, 98, 45, 0.13, 0.4);
const arp = [523.25, 659.25, 783.99, 1046.5];
arp.forEach((f, i) => chime(9.55 + i * 0.065, f, 0.1 - i * 0.01, 2.4, (i - 1.5) * 0.3));
chime(10.35, 1318.5, 0.08, 2.2, 0.2); // 任务创建成功小高音

// 8) 简易多抽头混响（让声音有空间感）
const taps = [
  {d: 0.071, g: 0.24},
  {d: 0.113, g: 0.2},
  {d: 0.173, g: 0.16},
  {d: 0.241, g: 0.12},
  {d: 0.337, g: 0.09},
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

// 9) 淡出 + 归一化 + 写 WAV
let peak = 0;
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const masterFade =
    Math.min(1, t / 0.08) * Math.min(1, (DUR - t) / 0.75);
  const l = (left[i] + revL[i]) * masterFade;
  const r = (right[i] + revR[i]) * masterFade;
  peak = Math.max(peak, Math.abs(l), Math.abs(r));
}
const gain = 0.78 / (peak || 1);
const buf = Buffer.alloc(44 + N * 4);
buf.write('RIFF', 0);
buf.writeUInt32LE(36 + N * 4, 4);
buf.write('WAVE', 8);
buf.write('fmt ', 12);
buf.writeUInt32LE(16, 16);
buf.writeUInt16LE(1, 20); // PCM
buf.writeUInt16LE(2, 22); // stereo
buf.writeUInt32LE(SR, 24);
buf.writeUInt32LE(SR * 4, 28);
buf.writeUInt16LE(4, 32);
buf.writeUInt16LE(16, 34);
buf.write('data', 36);
buf.writeUInt32LE(N * 4, 40);
for (let i = 0; i < N; i++) {
  const l = Math.max(-1, Math.min(1, left[i] + revL[i]));
  // 重新读取已乘 masterFade 之前的干净值会削波，直接在线性域重算一次：
  void l;
  const t = i / SR;
  const mf = Math.min(1, t / 0.08) * Math.min(1, (DUR - t) / 0.75);
  const outL = Math.max(-1, Math.min(1, (left[i] + revL[i]) * mf * gain));
  const outR = Math.max(-1, Math.min(1, (right[i] + revR[i]) * mf * gain));
  buf.writeInt16LE(Math.round(outL * 32767), 44 + i * 4);
  buf.writeInt16LE(Math.round(outR * 32767), 44 + i * 4 + 2);
}
fs.writeFileSync(outPath, buf);
console.log(`Soundtrack written: ${outPath} (${(buf.length / 1024 / 1024).toFixed(2)} MB)`);
