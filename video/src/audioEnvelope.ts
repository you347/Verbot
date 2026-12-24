import {TIMING} from './theme';

export const clamp = (v: number, lo: number, hi: number): number =>
  Math.min(hi, Math.max(lo, v));

export const lerp = (a: number, b: number, p: number): number => a + (b - a) * p;

export const smoothstep = (edge0: number, edge1: number, x: number): number => {
  const u = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return u * u * (3 - 2 * u);
};

/** 模拟真实人声的离散音节包络（确定性、逐帧一致） */
export const syllableEnvelope = (t: number): number => {
  const peaks: Array<[number, number, number]> = [
    [TIMING.syllables[0], 0.085, 0.72], // 你
    [TIMING.syllables[1], 0.115, 1.0], // 好
    [TIMING.syllables[2], 0.1, 0.86], // 沃
    [TIMING.syllables[3], 0.085, 0.92], // 博
    [TIMING.syllables[4], 0.11, 0.78], // 特
  ];
  let e = 0;
  for (const [p, w, a] of peaks) {
    const u = (t - p) / w;
    e += a * Math.exp(-u * u);
  }
  // 发音内部微颤，避免机械高斯形
  const flutter = 0.85 + 0.15 * Math.sin(t * 58) * Math.cos(t * 31);
  return clamp(e * flutter, 0, 1);
};

/** 指令说话包络：6.3s 起，7.53s 短暂逗号停顿，8.65s 说完 */
export const commandEnvelope = (t: number): number => {
  const {speechStart, speechEnd} = TIMING;
  if (t < speechStart - 0.1 || t > speechEnd + 0.15) return 0;
  const win = smoothstep(speechStart - 0.05, speechStart + 0.22, t) *
    (1 - smoothstep(speechEnd - 0.22, speechEnd + 0.05, t));
  const commaDip = 1 - 0.82 * Math.exp(-Math.pow((t - 7.53) / 0.075, 2));
  const syllable =
    0.5 +
    0.5 * Math.abs(Math.sin(t * 21.5 + Math.sin(t * 6.1) * 1.6)) *
      (0.72 + 0.28 * Math.sin(t * 9.7));
  return clamp(win * commaDip * syllable, 0, 1);
};

export const formatClock = (baseSeconds: number, elapsed: number): string => {
  const total = Math.floor(baseSeconds + elapsed);
  const hh = String(Math.floor(total / 3600) % 24).padStart(2, '0');
  const mm = String(Math.floor(total / 60) % 60).padStart(2, '0');
  const ss = String(total % 60).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
};
