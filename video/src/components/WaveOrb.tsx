import React from 'react';
import {C} from '../theme';
import {clamp} from '../audioEnvelope';

interface WaveOrbProps {
  t: number;
  envelope: number; // 0..1
  size: number; // 容器直径（px）
  bars?: number;
  showCoreIcon?: boolean;
}

// 插值颜色辅助（aurora 频谱：薰衣草 -> 品牌紫 -> 蓝 -> 薄荷）
const hexToRgb = (hex: string): [number, number, number] => {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};
const mix = (a: [number, number, number], b: [number, number, number], p: number) =>
  a.map((v, i) => Math.round(v + (b[i] - v) * p));

const STOPS = [hexToRgb('#C9C2FF'), hexToRgb('#9B91F7'), hexToRgb('#5B9DFF'), hexToRgb('#52C9A0')];
const barColor = (angleFrac: number): string => {
  // angleFrac in 0..1，首尾同色保证圆环闭合
  const f = ((angleFrac % 1) + 1) % 1;
  const seg = f * (STOPS.length - 1);
  const idx = Math.min(STOPS.length - 2, Math.floor(seg));
  const local = seg - idx;
  const [r, g, b] = mix(STOPS[idx], STOPS[idx + 1], local);
  return `rgb(${r},${g},${b})`;
};

export const WaveOrb: React.FC<WaveOrbProps> = ({
  t,
  envelope,
  size,
  bars = 72,
  showCoreIcon = false,
}) => {
  const e = clamp(envelope, 0, 1.2);
  const half = size / 2;
  const coreR = size * 0.21;
  const innerR = size * 0.275;
  const maxBarLen = size * 0.175;

  const lines = [];
  for (let i = 0; i < bars; i++) {
    const frac = i / bars;
    const theta = frac * Math.PI * 2;
    // 多谐波叠加产生自然声浪起伏
    const wave1 = Math.sin(theta * 3 - t * 3.4) * 0.5 + 0.5;
    const wave2 = Math.sin(theta * 5 + t * 5.1) * 0.5 + 0.5;
    const wave3 = Math.sin(theta * 9 - t * 7.3) * 0.5 + 0.5;
    const localAmp = (wave1 * 0.45 + wave2 * 0.35 + wave3 * 0.2);
    const breathe = 0.12 + 0.06 * Math.sin(t * 2.2 + theta * 2);
    const barLen = (breathe + e * (0.35 + 0.65 * localAmp)) * maxBarLen;
    const r1 = innerR + 3;
    const r2 = r1 + barLen;
    const cos = Math.cos(theta);
    const sin = Math.sin(theta);
    lines.push(
      <line
        key={i}
        x1={half + r1 * cos}
        y1={half + r1 * sin}
        x2={half + r2 * cos}
        y2={half + r2 * sin}
        stroke={barColor(frac)}
        strokeWidth={Math.max(3, size * 0.014)}
        strokeLinecap="round"
        opacity={clamp(0.42 + e * 0.6 + localAmp * 0.2, 0, 1)}
      />
    );
  }

  const coreScale = 1 + e * 0.12;

  return (
    <div
      style={{
        position: 'relative',
        width: size,
        height: size,
      }}
    >
      {/* 外圈柔光晕 */}
      <div
        style={{
          position: 'absolute',
          inset: '-18%',
          borderRadius: '50%',
          background:
            'radial-gradient(circle, rgba(155,145,247,0.34) 0%, rgba(91,157,255,0.16) 38%, rgba(82,201,160,0.05) 62%, rgba(0,0,0,0) 74%)',
          transform: `scale(${0.95 + e * 0.35})`,
          opacity: 0.85,
        }}
      />
      {/* SVG 环形声波 */}
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}}
      >
        <circle
          cx={half}
          cy={half}
          r={innerR - 6}
          fill="none"
          stroke="rgba(155,145,247,0.16)"
          strokeWidth={1.5}
        />
        {lines}
      </svg>
      {/* 发光球体核心 */}
      <div
        style={{
          position: 'absolute',
          left: half - coreR,
          top: half - coreR,
          width: coreR * 2,
          height: coreR * 2,
          borderRadius: '50%',
          background:
            'radial-gradient(circle at 32% 28%, rgba(255,255,255,0.96) 0%, rgba(226,221,255,0.96) 18%, rgba(176,166,255,0.95) 44%, rgba(124,107,236,0.95) 74%, rgba(72,52,170,0.96) 100%)',
          boxShadow: `
            0 0 ${40 + e * 50}px rgba(155,145,247,${0.45 + e * 0.3}),
            0 0 ${100 + e * 80}px rgba(91,157,255,${0.2 + e * 0.18}),
            inset 0 ${-8 - e * 6}px ${20 + e * 10}px rgba(54,34,140,0.38),
            inset 0 4px 12px rgba(255,255,255,0.55)
          `,
          transform: `scale(${coreScale})`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {showCoreIcon ? (
          <svg width={coreR * 0.72} height={coreR * 0.72} viewBox="0 0 24 24" fill="none">
            <rect x="9" y="2.5" width="6" height="12" rx="3" fill="#2A2166" />
            <path
              d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"
              stroke="#2A2166"
              strokeWidth="2.4"
              strokeLinecap="round"
            />
          </svg>
        ) : null}
      </div>
      <div style={{display: 'none', color: C.brand}} />
    </div>
  );
};
