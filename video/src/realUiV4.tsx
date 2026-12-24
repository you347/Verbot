import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {C, FONT_CN, FONT_MONO} from './theme';

export const FPS = 60;
export const TOTAL_FRAMES = 5400; // 90.0s @ 60fps

type Box = {x: number; y: number; w: number; h: number};
type Norm = {x: number; y: number; w: number; h: number};

// 全部来自 4 份真实 DOM 测量 manifest 的局部归一化坐标
const N = {
  wbComposer: {x: 0.231, y: 0.3381, w: 0.4271, h: 0.3079},
  wbTree: {x: 0, y: 0, w: 0.125, h: 1},
  typingInput: {x: 0.2315, y: 0.4122, w: 0.426, h: 0.0389},
  typingComposer: {x: 0.231, y: 0.4112, w: 0.4271, h: 0.1616},
  runTracker: {x: 0.763, y: 0.0481, w: 0.2188, h: 0.9519},
  runCenter: {x: 0.1266, y: 0, w: 0.6359, h: 1},
  runComposer: {x: 0.2227, y: 0.6514, w: 0.4437, h: 0.3486},
  voiceCapturePanelCard: {x: 0.0233, y: 0.678, w: 0.9534, h: 0.1395},
  voiceCapturePanelTimer: {x: 0.8493, y: 0.6888, w: 0.1085, h: 0.0193},
  needsBody: {x: 0.2257, y: 0.0621, w: 0.5486, h: 0.5951},
  needsFirstGroup: {x: 0.24, y: 0.0848, w: 0.52, h: 0.1024},
  autonomyApprove: {x: 0.7016, y: 0.3362, w: 0.025, h: 0.0246},
  autonomyList: {x: 0.1923, y: 0.2884, w: 0.6154, h: 0.1742},
  schedFirstRow: {x: 0.1923, y: 0.1691, w: 0.6428, h: 0.0455},
  schedTable: {x: 0.1923, y: 0.1312, w: 0.6154, h: 0.2197},
  reportsFirstCard: {x: 0.1923, y: 0.1312, w: 0.1988, h: 0.1384},
  capTimer: {x: 0.8664, y: 0.0778, w: 0.1138, h: 0.1387},
  planSteps: {x: 0.3438, y: 0.242, w: 0.3125, h: 0.2805},
  planConfirm: {x: 0.6104, y: 0.6224, w: 0.0458, h: 0.0296},
  inlinePlanConfirm: {x: 0.2159, y: 0.9092, w: 0.0902, h: 0.0613},
  inlineAllow: {x: 0.0524, y: 0.7751, w: 0.0878, h: 0.0684},
  permCardAllow: {x: 0.0679, y: 0.7749, w: 0.1286, h: 0.0511},
  permCardCmd: {x: 0.3125, y: 0.4593, w: 0.5964, h: 0.1058},
  permFullCommand: {x: 0.4453, y: 0.4794, w: 0.174, h: 0.0537},
  permFullAllow: {x: 0.374, y: 0.6395, w: 0.0375, h: 0.0259},
  execRow: {x: 0.0276, y: 0.6486, w: 0.9724, h: 0.0777},
  compFirstFile: {x: 0.0256, y: 0.3864, w: 0.9488, h: 0.0749},
  dmTaskRow: {x: 0, y: 0.8189, w: 1, h: 0.1811},
  dispatchRow: {x: 0, y: 0.7865, w: 1, h: 0.2135},
  petBubble: {x: 0.1932, y: 0.9359, w: 0.6061, h: 0.053},
};

const DIM = {
  full: {w: 3840, h: 2160},
  schedules: {w: 3354, h: 2112},
  reports: {w: 3354, h: 2112},
  needs: {w: 3354, h: 2112},
  autonomy: {w: 3354, h: 2112},
  memory: {w: 2890, h: 2112},
  voicePanel: {w: 1373, h: 2397},
  inlineApproval: {w: 1640, h: 818},
  permCard: {w: 1120, h: 1100},
  inlinePlan: {w: 1642, h: 884},
  completion: {w: 1642, h: 856},
  execTree: {w: 1234, h: 1894},
  daymind: {w: 592, h: 192},
  dispatch: {w: 592, h: 558},
  pet: {w: 1056, h: 2152},
};

function boxW(x: number, y: number, w: number, dim: {w: number; h: number}): Box {
  return {x, y, w, h: (w * dim.h) / dim.w};
}
function boxH(x: number, y: number, h: number, dim: {w: number; h: number}): Box {
  return {x, y, w: (h * dim.w) / dim.h, h};
}
function mapRect(box: Box, n: Norm): Box {
  return {x: box.x + n.x * box.w, y: box.y + n.y * box.h, w: n.w * box.w, h: n.h * box.h};
}
function center(b: Box) {
  return {x: b.x + b.w / 2, y: b.y + b.h / 2};
}
function clamp01(v: number) {
  return Math.max(0, Math.min(1, v));
}
function ease(frame: number, from: number, to: number) {
  return interpolate(frame, [from, to], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.bezier(0.22, 1, 0.36, 1),
  });
}
function spr(frame: number, delay = 0, damping = 16, stiffness = 120) {
  return spring({
    frame: Math.max(0, frame - delay),
    fps: 60,
    config: {damping, stiffness, mass: 0.9},
  });
}

const CHAPTERS = [
  {label: '全景服务', start: 0, dur: 480},
  {label: '语音交代', start: 480, dur: 720},
  {label: '计划会签', start: 1200, dur: 660},
  {label: '安全审批', start: 1860, dur: 840},
  {label: '自主拍板', start: 2700, dur: 600},
  {label: '多 Agent 执行', start: 3300, dur: 660},
  {label: '定时与交付', start: 3960, dur: 780},
  {label: '记忆与陪伴', start: 4740, dur: 660},
];

/* ----------------------------- 基础视觉组件 ----------------------------- */

const StageBg: React.FC<{
  glowPos?: string;
  glowColor?: string;
  children?: React.ReactNode;
  gridOpacity?: number;
}> = ({glowPos = '72% 50%', glowColor = 'rgba(110,92,230,0.20)', children, gridOpacity = 0.2}) => (
  <AbsoluteFill
    style={{
      background: `radial-gradient(ellipse 68% 68% at ${glowPos}, ${glowColor} 0%, rgba(10,11,18,0) 72%), linear-gradient(160deg, #0B0C14 0%, #07080D 100%)`,
      fontFamily: FONT_CN,
      overflow: 'hidden',
    }}
  >
    <div
      style={{
        position: 'absolute',
        inset: 0,
        opacity: gridOpacity,
        backgroundImage:
          'linear-gradient(rgba(255,255,255,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px)',
        backgroundSize: '80px 80px',
      }}
    />
    {children}
  </AbsoluteFill>
);

const BrowserCard: React.FC<{
  box: Box;
  src: string;
  radius?: number;
  glow?: string;
  opacity?: number;
  style?: React.CSSProperties;
}> = ({box, src, radius = 26, glow = 'rgba(155,145,247,0.26)', opacity = 1, style}) => (
  <div
    style={{
      position: 'absolute',
      left: box.x,
      top: box.y,
      width: box.w,
      height: box.h,
      opacity,
      borderRadius: radius,
      background: '#13141D',
      border: '1.5px solid rgba(255,255,255,0.14)',
      boxShadow: `0 34px 88px rgba(0,0,0,0.56), 0 0 70px ${glow}`,
      boxSizing: 'border-box',
      ...style,
    }}
  >
    <div style={{position: 'absolute', inset: 0, borderRadius: radius, overflow: 'hidden'}}>
      <Img src={staticFile(src)} style={{width: '100%', height: '100%', display: 'block'}} />
    </div>
  </div>
);

const TargetRing: React.FC<{
  rect: Box;
  color?: string;
  pad?: number;
  opacity?: number;
  frame: number;
  id: string;
}> = ({rect, color = C.brand, pad = 12, opacity = 1, frame, id}) => {
  if (opacity <= 0.01) return null;
  const pulse = 0.74 + 0.26 * Math.sin(frame * 0.14);
  return (
    <div
      data-ring-for={id}
      style={{
        position: 'absolute',
        left: rect.x - pad,
        top: rect.y - pad,
        width: rect.w + pad * 2,
        height: rect.h + pad * 2,
        borderRadius: 14,
        border: `3.5px solid ${color}`,
        boxShadow: `0 0 ${30 * pulse}px ${color}99, inset 0 0 ${16 * pulse}px ${color}44`,
        opacity,
        boxSizing: 'border-box',
        pointerEvents: 'none',
      }}
    />
  );
};

const CropWindow: React.FC<{
  box: Box;
  src: string;
  dim: {w: number; h: number};
  region: Norm;
  borderColor?: string;
  glow?: string;
  style?: React.CSSProperties;
}> = ({box, src, dim, region, borderColor = 'rgba(255,255,255,0.16)', glow = 'rgba(82,201,160,0.24)', style}) => {
  const rx = region.x * dim.w;
  const ry = region.y * dim.h;
  const rw = region.w * dim.w;
  const rh = region.h * dim.h;
  const scale = Math.min(box.w / rw, box.h / rh);
  const dispW = dim.w * scale;
  const dispH = dim.h * scale;
  const imgLeft = (box.w - rw * scale) / 2 - rx * scale;
  const imgTop = (box.h - rh * scale) / 2 - ry * scale;
  return (
    <div
      style={{
        position: 'absolute',
        left: box.x,
        top: box.y,
        width: box.w,
        height: box.h,
        borderRadius: 26,
        background: '#13141D',
        border: `1.5px solid ${borderColor}`,
        boxShadow: `0 34px 88px rgba(0,0,0,0.56), 0 0 70px ${glow}`,
        overflow: 'hidden',
        boxSizing: 'border-box',
        ...style,
      }}
    >
      <Img
        src={staticFile(src)}
        style={{position: 'absolute', left: imgLeft, top: imgTop, width: dispW, height: dispH, maxWidth: 'none'}}
      />
    </div>
  );
};

const Eyebrow: React.FC<{box: Box; text: string; color?: string; opacity?: number}> = ({
  box,
  text,
  color = C.brandLight,
  opacity = 1,
}) => (
  <div
    style={{
      position: 'absolute',
      left: box.x,
      top: box.y,
      width: box.w,
      height: box.h,
      borderRadius: box.h / 2,
      background: `${color}1A`,
      border: `1.5px solid ${color}55`,
      color,
      fontSize: 24,
      fontWeight: 700,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      whiteSpace: 'nowrap',
      boxSizing: 'border-box',
      opacity,
    }}
  >
    {text}
  </div>
);

const Headline: React.FC<{
  box: Box;
  lines: string[];
  fontSize?: number;
  color?: string;
  align?: React.CSSProperties['textAlign'];
  opacity?: number;
}> = ({box, lines, fontSize = 74, color = '#F5F6FA', align = 'left', opacity = 1}) => (
  <div style={{position: 'absolute', left: box.x, top: box.y, width: box.w, opacity, textAlign: align}}>
    {lines.map((ln, i) => (
      <div
        key={i}
        style={{
          fontSize,
          fontWeight: 800,
          color,
          lineHeight: 1.2,
          whiteSpace: 'nowrap',
          letterSpacing: 0.5,
          marginBottom: i < lines.length - 1 ? 14 : 0,
        }}
      >
        {ln}
      </div>
    ))}
  </div>
);

const Paragraph: React.FC<{box: Box; lines: string[]; fontSize?: number; color?: string; opacity?: number}> = ({
  box,
  lines,
  fontSize = 28,
  color = C.text2,
  opacity = 1,
}) => (
  <div style={{position: 'absolute', left: box.x, top: box.y, width: box.w, opacity}}>
    {lines.map((ln, i) => (
      <div key={i} style={{fontSize, color, lineHeight: 1.48, whiteSpace: 'nowrap', marginBottom: i < lines.length - 1 ? 8 : 0}}>
        {ln}
      </div>
    ))}
  </div>
);

const PointCard: React.FC<{
  box: Box;
  title: string;
  desc: string | string[];
  accent?: string;
  opacity?: number;
  translateY?: number;
  rotateZ?: number;
  scale?: number;
}> = ({box, title, desc, accent = C.brand, opacity = 1, translateY = 0, rotateZ = 0, scale = 1}) => (
  <div
    style={{
      position: 'absolute',
      left: box.x,
      top: box.y,
      width: box.w,
      height: box.h,
      borderRadius: 22,
      background: 'rgba(25,27,40,0.94)',
      border: `1.5px solid ${accent}5C`,
      padding: '24px 30px',
      boxSizing: 'border-box',
      opacity,
      transform: `translateY(${translateY}px) rotate(${rotateZ}deg) scale(${scale})`,
      transformOrigin: 'center center',
      boxShadow: `0 18px 44px rgba(0,0,0,0.36), 0 0 34px ${accent}18`,
      overflow: 'hidden',
    }}
  >
    <div style={{display: 'flex', alignItems: 'center', gap: 14, height: 40}}>
      <span style={{width: 10, height: 26, borderRadius: 5, background: accent, display: 'inline-block'}} />
      <span style={{fontSize: 32, fontWeight: 700, color: '#F4F5FB', whiteSpace: 'nowrap', lineHeight: 1.2}}>{title}</span>
    </div>
    <div style={{marginTop: 14, marginLeft: 24}}>
      {(Array.isArray(desc) ? desc : [desc]).map((d, i) => (
        <div key={i} style={{fontSize: 25, color: C.text2, lineHeight: 1.42, whiteSpace: 'nowrap', marginBottom: 4}}>
          {d}
        </div>
      ))}
    </div>
  </div>
);

const StatusPill: React.FC<{box: Box; text: string; color?: string; opacity?: number; bg?: string}> = ({
  box,
  text,
  color = C.mint,
  opacity = 1,
  bg = 'rgba(82,201,160,0.14)',
}) => (
  <div
    style={{
      position: 'absolute',
      left: box.x,
      top: box.y,
      width: box.w,
      height: box.h,
      borderRadius: 18,
      background: bg,
      border: `1.5px solid ${color}77`,
      color,
      fontSize: 27,
      fontWeight: 700,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      whiteSpace: 'nowrap',
      boxSizing: 'border-box',
      opacity,
    }}
  >
    {text}
  </div>
);

const Cursor: React.FC<{x: number; y: number; clickProgress?: number; opacity?: number}> = ({
  x,
  y,
  clickProgress = 0,
  opacity = 1,
}) => (
  <div style={{position: 'absolute', left: 0, top: 0, pointerEvents: 'none', opacity}}>
    {clickProgress > 0 && clickProgress < 1 ? (
      <div
        style={{
          position: 'absolute',
          left: x - 60,
          top: y - 60,
          width: 120,
          height: 120,
          borderRadius: 999,
          border: `4px solid rgba(82,201,160,${0.85 * (1 - clickProgress)})`,
          transform: `scale(${0.5 + clickProgress * 1.5})`,
        }}
      />
    ) : null}
    <svg width="52" height="52" viewBox="0 0 52 52" style={{position: 'absolute', left: x - 6, top: y - 6}}>
      <path d="M8 4 L8 40 L19 30 L28 47 L35 44 L26 27 L40 27 Z" fill="#F5F6FA" stroke="#11121B" strokeWidth="3" />
    </svg>
  </div>
);

const CutSweep: React.FC<{frame: number; cuts: number[]}> = ({frame, cuts}) => {
  let pos: number | null = null;
  for (const c of cuts) {
    const d = frame - c;
    if (d >= -7 && d <= 5) pos = clamp01((d + 7) / 12);
  }
  if (pos === null) return null;
  const x = pos * 5200 - 1200;
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: -300,
        width: 520,
        height: 2900,
        transform: 'rotate(18deg)',
        background:
          'linear-gradient(90deg, rgba(155,145,247,0) 0%, rgba(155,145,247,0.2) 50%, rgba(155,145,247,0) 100%)',
        pointerEvents: 'none',
      }}
    />
  );
};

/* ------------------------------ 顶部与底部 HUD ------------------------------ */

const Hud: React.FC<{frame: number}> = ({frame}) => {
  let chIdx = 0;
  for (let i = 0; i < CHAPTERS.length; i++) {
    if (frame >= CHAPTERS[i].start && (i === CHAPTERS.length - 1 || frame < CHAPTERS[i + 1].start)) chIdx = i;
  }
  const ch = CHAPTERS[chIdx];
  const sec = Math.floor(frame / 60);
  const mm = String(Math.floor(sec / 60)).padStart(2, '0');
  const ss = String(sec % 60).padStart(2, '0');
  const opacity = ease(frame, 6, 28);
  const x0 = 80;
  const segW = (3680 - 7 * 12) / 8;
  return (
    <>
      <div
        style={{
          position: 'absolute',
          left: x0,
          top: 28,
          width: 1900,
          height: 62,
          display: 'flex',
          alignItems: 'center',
          gap: 22,
          opacity,
        }}
      >
        <div
          style={{
            height: 56,
            padding: '0 24px',
            borderRadius: 16,
            background: 'linear-gradient(135deg, rgba(155,145,247,0.28), rgba(91,157,255,0.14))',
            border: '1.5px solid rgba(155,145,247,0.5)',
            display: 'flex',
            alignItems: 'center',
            fontSize: 28,
            fontWeight: 800,
            color: '#F5F6FA',
          }}
        >
          Verbot
        </div>
        <div style={{fontSize: 24, color: C.text2, fontWeight: 500, whiteSpace: 'nowrap'}}>
          真实产品界面 · 特色服务与差异化能力
        </div>
      </div>
      <div
        style={{
          position: 'absolute',
          right: 80,
          top: 36,
          width: 760,
          height: 50,
          display: 'flex',
          justifyContent: 'flex-end',
          alignItems: 'center',
          gap: 24,
          opacity,
        }}
      >
        <span style={{fontSize: 26, color: C.brandLight, fontWeight: 700}}>{ch.label}</span>
        <span style={{fontSize: 22, color: C.text3, fontFamily: FONT_MONO}}>
          {mm}:{ss} / 01:30
        </span>
      </div>
      {CHAPTERS.map((c, i) => {
        const sx = x0 + i * (segW + 12);
        const fill = clamp01((frame - c.start) / c.dur);
        return (
          <React.Fragment key={c.label}>
            <div
              style={{
                position: 'absolute',
                left: sx,
                top: 2112,
                width: segW,
                height: 8,
                borderRadius: 4,
                background: 'rgba(255,255,255,0.09)',
                overflow: 'hidden',
                opacity,
              }}
            >
              <div style={{width: `${fill * 100}%`, height: '100%', background: i === chIdx ? C.mint : C.brand}} />
            </div>
            <div
              style={{
                position: 'absolute',
                left: sx,
                top: 2064,
                width: segW,
                height: 30,
                fontSize: 20,
                fontWeight: i === chIdx ? 700 : 500,
                color: i === chIdx ? '#F2F0FF' : C.text3,
                textAlign: 'center',
                lineHeight: '30px',
                whiteSpace: 'nowrap',
                opacity,
              }}
            >
              {c.label}
            </div>
          </React.Fragment>
        );
      })}
    </>
  );
};

/* ============================ S0 全景：3D 扇形纵深展开 ============================ */
const S0Overview: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 264) {
    const t = f - 264;
    const enter = spr(t, 0, 18, 110);
    const wbBox = boxW(110, 330, 2180, DIM.full);
    return (
      <StageBg glowPos="70% 55%" glowColor="rgba(110,92,230,0.24)">
        <div
          style={{
            position: 'absolute',
            inset: 0,
            transform: `translateX(${(1 - enter) * -120}px) scale(${0.95 + 0.05 * enter})`,
            transformOrigin: 'center center',
            opacity: ease(t, 0, 12),
          }}
        >
          <BrowserCard box={wbBox} src="ui/workbench-home.png" glow="rgba(155,145,247,0.3)" />
        </div>
        <TargetRing
          rect={mapRect(wbBox, N.wbTree)}
          color={C.mint}
          frame={f}
          opacity={ease(t, 36, 52) * (1 - ease(t, 100, 116))}
          id="s0-tree"
        />
        <TargetRing rect={mapRect(wbBox, N.wbComposer)} color={C.brand} frame={f} opacity={ease(t, 104, 120)} id="s0-composer" />

        <Eyebrow box={{x: 2380, y: 330, w: 460, h: 52}} text="一站式桌面协作工作台" opacity={ease(t, 6, 20)} />
        <Headline box={{x: 2380, y: 402, w: 1350}} lines={['从一句交代开始']} fontSize={72} opacity={ease(t, 10, 26)} />
        <Paragraph
          box={{x: 2380, y: 514}}
          lines={['不必先学复杂提示词，把你想做的事', '直接说出来，剩下的流程由它推进。']}
          fontSize={29}
          opacity={ease(t, 18, 34)}
        />
        {[
          {t: '直接交代任务', d: '一句话或一段语音进入工作台，不用自己拆解流程', c: C.brand},
          {t: '项目与任务分区', d: '左侧项目树按项目归档，正在执行的任务一眼可见', c: C.blue},
          {t: '「需要我」集中收口', d: '要你拍板确认的事单独汇聚，不埋进聊天记录里', c: C.mint},
        ].map((c, i) => (
          <PointCard
            key={c.t}
            box={{x: 2380, y: 688 + i * 246, w: 1350, h: 206}}
            title={c.t}
            desc={c.d}
            accent={c.c}
            opacity={ease(t, 26 + i * 22, 44 + i * 22)}
            translateY={(1 - ease(t, 26 + i * 22, 44 + i * 22)) * 40}
          />
        ))}
        <div style={{position: 'absolute', left: 2380, top: 1470, width: 1350, opacity: ease(t, 88, 108)}}>
          {['计划先确认', '危险动作要审批', '多 Agent 并发', '到点自动干', '记忆可审核', '日程笔记联动'].map((chip, i) => {
            const col = i % 3;
            const row = Math.floor(i / 3);
            return (
              <div
                key={chip}
                style={{
                  position: 'absolute',
                  left: col * 450,
                  top: row * 80,
                  width: 420,
                  height: 60,
                  borderRadius: 14,
                  background: 'rgba(255,255,255,0.05)',
                  border: '1px solid rgba(255,255,255,0.12)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 24,
                  color: C.text2,
                }}
              >
                {chip}
              </div>
            );
          })}
        </div>
      </StageBg>
    );
  }

  const items = [
    {src: 'ui/workbench-home.png', dim: DIM.full, x: 60, y: 980, w: 1220, ry: -24, rz: -7, cap: '工作台与项目树'},
    {src: 'ui/schedules.png', dim: DIM.schedules, x: 480, y: 700, w: 1140, ry: -15, rz: -4, cap: '定时自动执行'},
    {src: 'ui/v3-voice-full.png', dim: DIM.full, x: 1290, y: 620, w: 1260, ry: 0, rz: 0, cap: '语音直接交代'},
    {src: 'ui/reports.png', dim: DIM.reports, x: 2220, y: 700, w: 1140, ry: 15, rz: 4, cap: '交付成品简报'},
    {src: 'ui/task-running.png', dim: DIM.full, x: 2560, y: 980, w: 1220, ry: 24, rz: 7, cap: '多 Agent 协同'},
  ];
  const exitP = ease(f, 244, 264);
  return (
    <StageBg glowPos="50% 38%" glowColor="rgba(110,92,230,0.26)">
      <Eyebrow box={{x: 1560, y: 158, w: 720, h: 54}} text="Verbot · 桌面 AI 协作助手" opacity={ease(f, 4, 20)} />
      <Headline
        box={{x: 420, y: 234, w: 3000}}
        lines={['交代一件事，交付一整串结果']}
        fontSize={82}
        align="center"
        opacity={ease(f, 8, 26)}
      />
      <Paragraph
        box={{x: 520, y: 360, w: 2800}}
        lines={['从语音输入、计划会签，到多工具执行、定时交付与桌面陪伴']}
        fontSize={31}
        opacity={ease(f, 18, 38)}
      />
      <div style={{position: 'absolute', inset: 0, perspective: '2200px'}}>
        {items.map((it, i) => {
          const b = boxW(it.x, it.y, it.w, it.dim);
          const p = spr(f, 8 + i * 11, 16, 120);
          const cxShift = (it.x + it.w / 2 - 1920) * 0.22 * (1 - p) + (i - 2) * 130 * exitP;
          return (
            <div
              key={it.src}
              style={{
                position: 'absolute',
                left: b.x,
                top: b.y,
                width: b.w,
                height: b.h,
                transform: `translate3d(${cxShift}px, ${(1 - p) * 360 + exitP * 120}px, ${(1 - p) * -500 - exitP * 400}px) rotateY(${it.ry * p}deg) rotateZ(${it.rz * p}deg)`,
                opacity: clamp01(p * 1.4) * (1 - exitP),
                borderRadius: 24,
                overflow: 'hidden',
                border: '1.5px solid rgba(255,255,255,0.18)',
                boxShadow: '0 40px 90px rgba(0,0,0,0.62), 0 0 60px rgba(155,145,247,0.22)',
                zIndex: i === 2 ? 10 : 5 - Math.abs(i - 2),
                background: '#13141D',
              }}
            >
              <Img src={staticFile(it.src)} style={{width: '100%', height: '100%', display: 'block'}} />
            </div>
          );
        })}
      </div>
      {items.map((it, i) => (
        <StatusPill
          key={it.cap}
          box={{x: it.x + it.w / 2 - 180, y: 1886, w: 360, h: 58}}
          text={it.cap}
          color={i === 2 ? C.mint : C.brandLight}
          bg={i === 2 ? 'rgba(82,201,160,0.14)' : 'rgba(155,145,247,0.1)'}
          opacity={ease(f, 34 + i * 8, 54 + i * 8) * (1 - exitP)}
        />
      ))}
    </StageBg>
  );
};

/* ======================= S1 语音：声波涟漪 + 收音计时 + 贝塞尔飞行 ======================= */
const S1Voice: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 450) {
    const t = f - 450;
    const box = boxW(110, 340, 2240, DIM.full);
    const rInput = mapRect(box, N.typingInput);
    const wipe = ease(t, 0, 22);
    const flyP = ease(t, 20, 96);
    const start = {x: 1080, y: 200};
    const end = center(rInput);
    const ctrl = {x: (start.x + end.x) / 2 - 160, y: Math.min(start.y, end.y) - 280};
    const fx = (1 - flyP) * (1 - flyP) * start.x + 2 * (1 - flyP) * flyP * ctrl.x + flyP * flyP * end.x;
    const fy = (1 - flyP) * (1 - flyP) * start.y + 2 * (1 - flyP) * flyP * ctrl.y + flyP * flyP * end.y;
    const pillOpacity = ease(t, 8, 18) * (1 - ease(t, 95, 106));
    const pillScale = 1 - 0.3 * flyP;
    const clicked = t >= 102;
    const cPos = {
      x: start.x + (end.x - start.x) * ease(t, 10, 92),
      y: start.y + (end.y - start.y) * ease(t, 10, 92) - 140 * Math.sin(Math.PI * ease(t, 10, 92)),
    };
    return (
      <StageBg glowPos="34% 55%" glowColor="rgba(91,157,255,0.2)">
        <BrowserCard
          box={box}
          src="ui/voice-typing.png"
          glow="rgba(91,157,255,0.3)"
          style={{clipPath: `inset(0 ${(1 - wipe) * 100}% 0 0 round 26px)`}}
        />
        <TargetRing rect={rInput} color={clicked ? C.mint : C.brand} frame={f} opacity={ease(t, 6, 16)} id="s1-input" />
        <TargetRing
          rect={mapRect(box, N.typingComposer)}
          color={C.mint}
          frame={f}
          pad={16}
          opacity={ease(t, 110, 124) * 0.72}
          id="s1-composer"
        />

        <Eyebrow box={{x: 2460, y: 290, w: 460, h: 52}} text="从语音到任务" color={C.mint} opacity={ease(t, 6, 20)} />
        <Headline
          box={{x: 2460, y: 366}}
          lines={['识别出的文字，', '直接成为任务指令']}
          fontSize={68}
          opacity={ease(t, 12, 30)}
        />
        <Paragraph
          box={{x: 2460, y: 576}}
          lines={['说完不用反复确认格式，指令原文进入', '工作台输入框，接着走计划与审批流程。']}
          fontSize={27}
          opacity={ease(t, 22, 38)}
        />
        {[
          {t: '① 语音转写完成', d: '识别结果完整保留，停顿后自动收口', c: C.brand},
          {t: '② 自动填入工作台', d: '指令落到真实输入框，所见即所得', c: C.blue},
          {t: '③ 进入计划与执行', d: '可先看计划再确认，也可直接下发', c: C.mint},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 2460, y: 766 + i * 238, w: 1260, h: 198}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 40 + i * 24, 58 + i * 24)}
            translateY={(1 - ease(t, 40 + i * 24, 58 + i * 24)) * 32}
          />
        ))}
        <StatusPill
          box={{x: 2460, y: 1516, w: 1260, h: 78}}
          text="✓ 指令已就位：例会纪要 + 竞品对比 + 五点前出周报"
          color={C.mint}
          opacity={ease(t, 106, 120)}
        />

        {pillOpacity > 0.01 && (
          <div
            style={{
              position: 'absolute',
              left: fx - 230,
              top: fy - 40,
              width: 460,
              height: 80,
              borderRadius: 40,
              background: 'linear-gradient(135deg, rgba(155,145,247,0.96), rgba(91,157,255,0.96))',
              boxShadow: '0 20px 50px rgba(91,157,255,0.45)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#0B0C14',
              fontSize: 27,
              fontWeight: 800,
              opacity: pillOpacity,
              transform: `scale(${pillScale})`,
              whiteSpace: 'nowrap',
            }}
          >
            语音指令已转写
          </div>
        )}
        <Cursor
          x={cPos.x + 150}
          y={cPos.y + 30}
          opacity={ease(t, 10, 20) * (1 - ease(t, 112, 126))}
          clickProgress={t >= 94 && t <= 106 ? (t - 94) / 12 : 0}
        />
      </StageBg>
    );
  }

  const panelBox = boxH(1540, 156, 1770, DIM.voicePanel);
  const rCard = mapRect(panelBox, N.voiceCapturePanelCard);
  const slideP = spr(f, 4, 18, 110);
  const elapsed = f < 300 ? 12 - ease(f, 30, 300) * 6.8 : 5.2;
  const silenceLeft = f < 310 ? 0.9 : Math.max(0, 0.9 * (1 - ease(f, 310, 380)));
  const capped = f >= 382;
  const wavePhase = f * 0.18;
  return (
    <StageBg glowPos="72% 45%" glowColor="rgba(110,92,230,0.24)">
      {[0, 1, 2, 3].map((i) => {
        const r = 210 + ((f * 3.2 + i * 130) % 520);
        const op = 0.32 * (1 - ((f * 3.2 + i * 130) % 520) / 520);
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: 2050 - r,
              top: 760 - r,
              width: r * 2,
              height: r * 2,
              borderRadius: 999,
              border: `2.5px solid rgba(155,145,247,${op})`,
              pointerEvents: 'none',
            }}
          />
        );
      })}

      <BrowserCard
        box={panelBox}
        src="ui/voice-capture.png"
        glow="rgba(155,145,247,0.32)"
        style={{
          transform: `translateX(${(1 - slideP) * 560}px) perspective(1800px) rotateY(${(1 - slideP) * -16}deg)`,
          transformOrigin: 'right center',
        }}
      />
      <TargetRing rect={rCard} color={C.brand} frame={f} opacity={ease(f, 36, 52)} id="s1-capcard" />
      <TargetRing
        rect={mapRect(panelBox, N.voiceCapturePanelTimer)}
        color={C.mint}
        frame={f}
        opacity={ease(f, 70, 86)}
        id="s1-captimer"
      />

      <Eyebrow box={{x: 110, y: 166, w: 470, h: 52}} text="特色 01 · 语音直接交代任务" opacity={ease(f, 8, 24)} />
      <Headline
        box={{x: 110, y: 240}}
        lines={['喊一声「你好沃博特」，', '接着说事就行']}
        fontSize={70}
        opacity={ease(f, 14, 32)}
      />
      {[
        {t: '本地常驻唤醒', d: '唤醒词在本地识别，静音环境不往云端送语音', c: C.brand},
        {t: '收音时长与进度看得见', d: '开始录制时间、剩余秒数与进度条实时更新', c: C.blue},
        {t: '停顿自动收口转文字', d: '说完停顿约 0.9 秒自动结束，不用手动按停', c: C.mint},
      ].map((c, i) => (
        <PointCard
          key={c.t}
          box={{x: 110, y: 540 + i * 236, w: 1340, h: 196}}
          title={c.t}
          desc={c.d}
          accent={c.c}
          opacity={ease(f, 26 + i * 24, 46 + i * 24)}
          translateY={(1 - ease(f, 26 + i * 24, 46 + i * 24)) * 40}
        />
      ))}

      <div
        style={{
          position: 'absolute',
          left: 2680,
          top: 360,
          width: 1040,
          height: 1240,
          borderRadius: 28,
          background: 'linear-gradient(180deg, rgba(26,28,42,0.96), rgba(19,20,30,0.96))',
          border: '1.5px solid rgba(155,145,247,0.36)',
          boxShadow: '0 32px 80px rgba(0,0,0,0.5), 0 0 60px rgba(155,145,247,0.18)',
          padding: '36px 42px',
          boxSizing: 'border-box',
          opacity: ease(f, 30, 52),
          transform: `translateY(${(1 - ease(f, 30, 52)) * 50}px)`,
        }}
      >
        <div style={{fontSize: 26, fontWeight: 700, color: C.brandLight, height: 38}}>收音窗口 · 实时状态</div>
        <div style={{marginTop: 34, display: 'flex', alignItems: 'flex-end', gap: 18, height: 150}}>
          <div
            style={{
              width: 360,
              fontSize: 112,
              fontWeight: 800,
              fontFamily: FONT_MONO,
              color: capped ? C.mint : '#F5F6FA',
              lineHeight: 1,
            }}
          >
            {capped ? '0.0' : elapsed.toFixed(1)}
          </div>
          <div style={{fontSize: 34, color: C.text3, paddingBottom: 14, whiteSpace: 'nowrap'}}>/ 12s 秒</div>
        </div>
        <div style={{marginTop: 34, height: 18, borderRadius: 9, background: 'rgba(255,255,255,0.08)', overflow: 'hidden'}}>
          <div
            style={{
              width: `${(capped ? 1 : elapsed / 12) * 100}%`,
              height: '100%',
              background: capped ? C.mint : 'linear-gradient(90deg, #9B91F7, #5B9DFF)',
            }}
          />
        </div>
        <div style={{marginTop: 44, height: 110, display: 'flex', alignItems: 'center', gap: 12}}>
          {Array.from({length: 28}).map((_, i) => {
            const h = capped
              ? 12
              : 14 + Math.abs(Math.sin(wavePhase + i * 0.55) * Math.cos(wavePhase * 0.6 + i * 0.21)) * 78;
            return (
              <div
                key={i}
                style={{
                  width: 22,
                  height: h,
                  borderRadius: 8,
                  background: capped ? C.mint : i % 3 === 0 ? C.brand : C.blue,
                  opacity: 0.85,
                }}
              />
            );
          })}
        </div>
        <div style={{marginTop: 44, fontSize: 26, color: C.text2, height: 40}}>
          {capped
            ? '状态：停顿检测完成，正在整理指令'
            : f < 310
              ? '状态：正在聆听你的指令…'
              : `停顿检测：约 ${silenceLeft.toFixed(1)}s 后自动收口`}
        </div>
        <div
          style={{
            marginTop: 34,
            padding: '24px 28px',
            borderRadius: 18,
            background: 'rgba(255,255,255,0.045)',
            border: '1px solid rgba(255,255,255,0.1)',
            fontSize: 27,
            color: '#F2F3FA',
            lineHeight: 1.5,
            height: 186,
            boxSizing: 'border-box',
          }}
        >
          <div style={{fontSize: 22, color: C.text3, marginBottom: 12}}>实时转写内容</div>
          <div style={{whiteSpace: 'nowrap'}}>「帮我把今天的例会纪要和竞品对比</div>
          <div style={{whiteSpace: 'nowrap'}}>整理成一页周报」</div>
        </div>
      </div>
    </StageBg>
  );
};

/* ======================= S2 计划：蓝图揭幕 + 步骤轨道 + 内联计划滑入 ======================= */
const S2Plan: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 456) {
    const t = f - 456;
    const box = boxW(140, 340, 2140, DIM.inlinePlan);
    const p = spr(t, 0, 16, 120);
    return (
      <StageBg glowPos="30% 50%" glowColor="rgba(82,201,160,0.16)">
        <BrowserCard
          box={box}
          src="ui/v3-inline-plan-card.png"
          glow="rgba(82,201,160,0.28)"
          style={{
            opacity: clamp01(p * 1.4),
            transform: `perspective(2000px) translateX(${(1 - p) * -420}px) rotateY(${(1 - p) * 14}deg)`,
            transformOrigin: 'left center',
          }}
        />
        <TargetRing
          rect={mapRect(box, N.inlinePlanConfirm)}
          color={C.mint}
          frame={f}
          opacity={ease(t, 40, 56)}
          id="s2-inline-btn"
        />
        <Eyebrow box={{x: 2400, y: 340, w: 460, h: 52}} text="确认之后 · 回到会话" color={C.mint} opacity={ease(t, 8, 24)} />
        <Headline
          box={{x: 2400, y: 414}}
          lines={['计划回到对话里，', '一步步透明推进']}
          fontSize={70}
          opacity={ease(t, 14, 32)}
        />
        <Paragraph
          box={{x: 2400, y: 624}}
          lines={['计划卡片直接挂在会话流中，不用另开窗口，', '做到哪一步、卡在哪里，随时看得见。']}
          fontSize={28}
          opacity={ease(t, 26, 42)}
        />
        {[
          {t: '方案留存可追溯', d: '计划内容与确认记录留在当前任务上下文', c: C.brand},
          {t: '执行节奏你来控', d: '既可以确认后继续，也可以提出修改意见', c: C.blue},
          {t: '边做边可追问', d: '执行中还能继续补充要求，不用推倒重来', c: C.mint},
        ].map((c, i) => (
          <PointCard
            key={c.t}
            box={{x: 2400, y: 814 + i * 238, w: 1340, h: 198}}
            title={c.t}
            desc={c.d}
            accent={c.c}
            opacity={ease(t, 40 + i * 20, 58 + i * 20)}
            translateY={(1 - ease(t, 40 + i * 20, 58 + i * 20)) * 36}
          />
        ))}
        <StatusPill
          box={{x: 2400, y: 1554}}
          text="✓ 已确认的计划进入逐步执行轨道"
          color={C.mint}
          opacity={ease(t, 64, 80)}
        />
      </StageBg>
    );
  }

  const box = boxW(1300, 190, 2360, DIM.full);
  const unroll = ease(f, 4, 42);
  const rSteps = mapRect(box, N.planSteps);
  const rBtn = mapRect(box, N.planConfirm);
  const btnC = center(rBtn);
  const clickT = 390; // 20 + 6.5 = 26.5s 配乐点击音效
  const clickP = f >= clickT && f <= clickT + 14 ? (f - clickT) / 14 : 0;
  const curIn = ease(f, 320, 384);
  const cx = btnC.x + (1 - curIn) * 520 + 180 * (1 - curIn);
  const cy = btnC.y + (1 - curIn) * 340;

  return (
    <StageBg glowPos="58% 50%" glowColor="rgba(91,157,255,0.2)" gridOpacity={0.34}>
      {unroll > 0.01 && unroll < 0.99 && (
        <div
          style={{
            position: 'absolute',
            left: box.x - 30,
            top: box.y + box.h * unroll - 4,
            width: box.w + 60,
            height: 8,
            borderRadius: 4,
            background: 'linear-gradient(90deg, transparent, #5B9DFF, #9B91F7, transparent)',
            boxShadow: '0 0 40px rgba(91,157,255,0.9)',
          }}
        />
      )}
      <BrowserCard
        box={box}
        src="ui/v3-dialog-plan-full.png"
        glow="rgba(91,157,255,0.28)"
        style={{clipPath: `inset(0 0 ${(1 - unroll) * 100}% 0 0 round 26px)`}}
      />
      <TargetRing rect={rSteps} color={C.brand} frame={f} opacity={ease(f, 52, 68)} id="s2-steps" />
      <TargetRing rect={rBtn} color={C.mint} frame={f} opacity={ease(f, 160, 176)} id="s2-confirm" />

      <Eyebrow box={{x: 110, y: 170, w: 450, h: 52}} text="特色 02 · Plan 计划会签" color={C.blue} opacity={ease(f, 6, 22)} />
      <Headline box={{x: 110, y: 244}} lines={['先给你看清楚，', '确认了再动手']} fontSize={72} opacity={ease(f, 12, 28)} />
      <Paragraph
        box={{x: 110, y: 444}}
        lines={['不是接到指令就闷头乱跑，', '先把目标和步骤摊开给你审。']}
        fontSize={28}
        opacity={ease(f, 22, 38)}
      />
      <div
        style={{
          position: 'absolute',
          left: 142,
          top: 600,
          width: 4,
          height: 760 * ease(f, 18, 86),
          background: 'linear-gradient(180deg, #5B9DFF, #9B91F7, #52C9A0)',
          borderRadius: 2,
        }}
      />
      {[
        {t: '步骤顺序清楚', d: '先检索票据，再交叉核对金额与日期', c: C.blue},
        {t: '工具边界明确', d: '写明每一步调用哪个工具、产出什么', c: C.brand},
        {t: '风险提前交底', d: '哪些动作有风险、需要什么权限先说清', c: C.amber},
        {t: '一键确认执行', d: '点「确认执行」才正式开工，拒绝则终止', c: C.mint},
      ].map((s, i) => (
        <PointCard
          key={s.t}
          box={{x: 180, y: 560 + i * 208, w: 1040, h: 176}}
          title={s.t}
          desc={s.d}
          accent={s.c}
          opacity={ease(f, 26 + i * 18, 44 + i * 18)}
          translateY={(1 - ease(f, 26 + i * 18, 44 + i * 18)) * 30}
        />
      ))}
      <StatusPill
        box={{x: 110, y: 1440, w: 1110, h: 88}}
        text="✓ 已点击「确认执行」，开始按计划推进"
        color={C.mint}
        opacity={ease(f, clickT + 4, clickT + 18)}
      />
      <Cursor x={cx} y={cy} clickProgress={clickP} opacity={curIn} />
    </StageBg>
  );
};

/* ======================= S3 审批：左右推拉门对开 + 舞台聚光灯压暗 ======================= */
const S3Approval: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 360) {
    const t = f - 360;
    const box = boxW(80, 180, 2380, DIM.full);
    const rCmd = mapRect(box, N.permFullCommand);
    const rAllow = mapRect(box, N.permFullAllow);
    const cmdC = center(rCmd);
    const allowC = center(rAllow);
    const clickT = 132; // 37 + 2.2 = 39.2s 配乐点击
    const clickP = t >= clickT && t <= clickT + 14 ? (t - clickT) / 14 : 0;
    const curP = ease(t, 40, 126);
    const cx = allowC.x + (1 - curP) * 460;
    const cy = allowC.y + (1 - curP) * 300;
    const spotR = 680 + 26 * Math.sin(t * 0.08);
    return (
      <StageBg glowPos="28% 46%" glowColor="rgba(234,182,107,0.2)">
        <BrowserCard box={box} src="ui/v3-dialog-permission-full.png" glow="rgba(234,182,107,0.22)" />
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: `radial-gradient(circle ${spotR}px at ${cmdC.x + 110}px ${cmdC.y + 110}px, rgba(6,7,13,0) 38%, rgba(6,7,13,0.7) 100%)`,
            opacity: ease(t, 0, 20),
            pointerEvents: 'none',
          }}
        />
        <TargetRing rect={rCmd} color={C.amber} frame={f} opacity={ease(t, 14, 28)} id="s3-full-cmd" />
        <TargetRing
          rect={rAllow}
          color={t >= clickT ? C.mint : C.brand}
          frame={f}
          pad={9}
          opacity={ease(t, 42, 58)}
          id="s3-full-allow"
        />

        <Eyebrow box={{x: 2560, y: 186, w: 470, h: 52}} text="跨页面高风险把关" color={C.amber} opacity={ease(t, 4, 20)} />
        <Headline
          box={{x: 2560, y: 260}}
          lines={['危险命令摊开给你看，', '放不放行你说了算']}
          fontSize={64}
          opacity={ease(t, 10, 28)}
        />
        <Paragraph
          box={{x: 2560, y: 454}}
          lines={['不在你面前的审批，不会悄悄默认通过。', '命令参数、执行环境、影响范围全部写明。']}
          fontSize={27}
          opacity={ease(t, 18, 34)}
        />
        {[
          {t: '允许一次', d: '只放行当前这一次操作，下次再问', c: C.mint},
          {t: '本任务内允许', d: '本任务里同类安全操作不再反复打扰', c: C.brand},
          {t: '拒绝', d: '直接终止该危险动作，任务不会硬闯', c: C.coral},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 2560, y: 680 + i * 226, w: 1180, h: 186}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 30 + i * 20, 48 + i * 20)}
            translateY={(1 - ease(t, 30 + i * 20, 48 + i * 20)) * 32}
            rotateZ={(1 - ease(t, 30 + i * 20, 48 + i * 20)) * (i === 1 ? 4 : -4)}
          />
        ))}
        <StatusPill
          box={{x: 2560, y: 1390, w: 1180, h: 76}}
          text={t >= clickT ? '✓ 已批准本次命令，沙箱继续执行' : '等待你的审批决定…'}
          color={t >= clickT ? C.mint : C.amber}
          bg={t >= clickT ? 'rgba(82,201,160,0.14)' : 'rgba(234,182,107,0.1)'}
          opacity={ease(t, 56, 72)}
        />
        <Cursor x={cx} y={cy} clickProgress={clickP} opacity={ease(t, 40, 56) * (1 - ease(t, 156, 176))} />
      </StageBg>
    );
  }

  const leftBox = boxW(120, 470, 1720, DIM.inlineApproval);
  const rightBox = boxH(2040, 310, 1420, DIM.permCard);
  const leftP = ease(f, 0, 26);
  const rightP = ease(f, 6, 32);
  const rInAllow = mapRect(leftBox, N.inlineAllow);
  const rPermCmd = mapRect(rightBox, N.permCardCmd);
  const rPermAllow = mapRect(rightBox, N.permCardAllow);
  const inAllowC = center(rInAllow);
  const clickT = 252; // 31 + 4.2 = 35.2s 配乐点击音效
  const curP = ease(f, 150, 244);
  const cx = inAllowC.x + (1 - curP) * 380;
  const cy = inAllowC.y + (1 - curP) * 260;
  const clickP = f >= clickT && f <= clickT + 14 ? (f - clickT) / 14 : 0;

  return (
    <StageBg glowPos="50% 50%" glowColor="rgba(234,182,107,0.14)">
      {/* 中央推拉门光柱展开 */}
      <div
        style={{
          position: 'absolute',
          left: 1914,
          top: 200,
          width: 12,
          height: 1520,
          borderRadius: 6,
          background: 'linear-gradient(180deg, transparent, rgba(155,145,247,0.85), rgba(234,182,107,0.85), transparent)',
          transform: `scaleY(${ease(f, 0, 28)})`,
          boxShadow: '0 0 40px rgba(155,145,247,0.5)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          left: 120,
          top: 366,
          fontSize: 38,
          fontWeight: 800,
          color: '#F4F5FB',
          whiteSpace: 'nowrap',
          opacity: ease(f, 8, 24),
        }}
      >
        对话内就地审批 · 不打断思路
      </div>
      <div
        style={{
          position: 'absolute',
          left: 2040,
          top: 204,
          fontSize: 38,
          fontWeight: 800,
          color: '#F4F5FB',
          whiteSpace: 'nowrap',
          opacity: ease(f, 12, 28),
        }}
      >
        跨页面高风险动作 · 全局弹窗把关
      </div>

      <div
        style={{
          position: 'absolute',
          left: 120 + (1 - leftP) * -1900,
          top: 0,
          width: 1720,
          height: 2160,
          opacity: clamp01(leftP * 2),
        }}
      >
        <BrowserCard box={{...leftBox, x: 0}} src="ui/v3-inline-approval-card.png" glow="rgba(155,145,247,0.28)" />
      </div>
      <div
        style={{
          position: 'absolute',
          left: rightBox.x + (1 - rightP) * 1900,
          top: rightBox.y,
          width: rightBox.w,
          height: rightBox.h,
          opacity: clamp01(rightP * 2),
        }}
      >
        <BrowserCard box={{...rightBox, x: 0, y: 0}} src="ui/v3-permission-card.png" glow="rgba(234,182,107,0.28)" />
      </div>

      <TargetRing rect={rInAllow} color={f >= clickT ? C.mint : C.brand} frame={f} opacity={ease(f, 30, 46)} id="s3-inline-allow" />
      <TargetRing rect={rPermCmd} color={C.amber} frame={f} opacity={ease(f, 24, 40)} id="s3-perm-cmd" />
      <TargetRing
        rect={rPermAllow}
        color={C.mint}
        frame={f}
        opacity={ease(f, 196, 212)}
        id="s3-perm-allow"
      />

      {[
        {x: 120, t: '允许一次 · 只放行这一步'},
        {x: 1360, t: '本任务内允许 · 同类操作免重复问'},
        {x: 2600, t: '拒绝 · 立即终止该操作'},
      ].map((p, i) => (
        <StatusPill
          key={p.t}
          box={{x: p.x, y: 1830, w: 1120, h: 76}}
          text={p.t}
          color={i === 0 ? C.mint : i === 1 ? C.brandLight : C.coral}
          bg="rgba(24,26,38,0.95)"
          opacity={ease(f, 60 + i * 18, 80 + i * 18)}
        />
      ))}
      <Cursor
        x={cx}
        y={cy}
        clickProgress={clickP}
        opacity={ease(f, 150, 164) * (1 - ease(f, 282, 300))}
      />
    </StageBg>
  );
};

/* ================= S4 自主提案与需要我：抽屉层叠抽出 + 右侧抽屉滑入 ================= */
const S4Autonomy: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 330) {
    const t = f - 330;
    const box = boxW(1320, 280, 2400, DIM.needs);
    const p = spr(t, 0, 17, 120);
    return (
      <StageBg glowPos="68% 50%" glowColor="rgba(234,182,107,0.16)">
        <BrowserCard
          box={box}
          src="ui/needs-me.png"
          glow="rgba(234,182,107,0.26)"
          style={{
            opacity: clamp01(p * 1.4),
            transform: `translateX(${(1 - p) * 520}px)`,
          }}
        />
        <TargetRing
          rect={mapRect(box, N.needsFirstGroup)}
          color={C.amber}
          frame={f}
          opacity={ease(t, 36, 52)}
          id="s4-first-group"
        />
        <TargetRing
          rect={mapRect(box, N.needsBody)}
          color={C.brand}
          frame={f}
          pad={16}
          opacity={ease(t, 116, 132) * 0.55}
          id="s4-needs-body"
        />

        <Eyebrow box={{x: 100, y: 250, w: 440, h: 52}} text="需要我 · 集中待办收件箱" color={C.amber} opacity={ease(t, 6, 20)} />
        <Headline
          box={{x: 100, y: 324}}
          lines={['所有要你处理的事，', '都聚到一处']}
          fontSize={70}
          opacity={ease(t, 12, 30)}
        />
        <Paragraph
          box={{x: 100, y: 534}}
          lines={['不用翻遍每一个聊天窗口找问题，', '点「前往」就能直达对应任务处理。']}
          fontSize={28}
          opacity={ease(t, 22, 38)}
        />
        {[
          {t: '等待确认', d: 'Q2 品牌发布会执行计划已生成，等你拍板', c: C.amber},
          {t: '等待补充', d: '确认续约客户报价调整幅度（5% 还是 8%）', c: C.blue},
          {t: '等待验收', d: '跑完的结果放在这里，等你验收收货', c: C.mint},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 100, y: 738 + i * 238, w: 1140, h: 198}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 36 + i * 24, 56 + i * 24)}
            scale={0.92 + 0.08 * ease(t, 36 + i * 24, 58 + i * 24)}
          />
        ))}
        <StatusPill
          box={{x: 100, y: 1490, w: 1140, h: 76}}
          text="处理完一件少一件，不再被消息洪流淹没"
          color={C.brandLight}
          bg="rgba(155,145,247,0.1)"
          opacity={ease(t, 112, 130)}
        />
      </StageBg>
    );
  }

  const box = boxW(1420, 300, 2280, DIM.autonomy);
  const p = spr(f, 0, 17, 120);
  const rList = mapRect(box, N.autonomyList);
  const rApprove = mapRect(box, N.autonomyApprove);
  const apC = center(rApprove);
  const clickT = 228; // 45 + 3.8 = 48.8s 配乐盖章音
  const curP = ease(f, 120, 220);
  const cx = apC.x + (1 - curP) * 260;
  const cy = apC.y + (1 - curP) * 220;
  const clickP = f >= clickT && f <= clickT + 14 ? (f - clickT) / 14 : 0;
  const spread = ease(f, 0, 30);

  return (
    <StageBg glowPos="70% 50%" glowColor="rgba(82,201,160,0.15)">
      {/* 抽屉层叠底卡：抽出时向四周散开 */}
      {[
        {dx: -34, dy: -30, rot: -2.5, col: 'rgba(155,145,247,0.16)'},
        {dx: 34, dy: -52, rot: 2.2, col: 'rgba(91,157,255,0.14)'},
      ].map((b, i) => (
        <div
          key={i}
          style={{
            position: 'absolute',
            left: box.x + b.dx * spread,
            top: box.y + b.dy * spread,
            width: box.w,
            height: box.h,
            borderRadius: 26,
            background: 'rgba(24,26,38,0.85)',
            border: `1.5px solid ${b.col}`,
            transform: `rotate(${b.rot * spread}deg)`,
            transformOrigin: 'center center',
            opacity: 0.8,
          }}
        />
      ))}
      <BrowserCard
        box={box}
        src="ui/autonomy-inbox.png"
        glow="rgba(82,201,160,0.26)"
        style={{
          opacity: clamp01(p * 1.5),
          transform: `perspective(1800px) translateY(${(1 - p) * 260}px) rotateX(${(1 - p) * 16}deg)`,
          transformOrigin: 'center bottom',
        }}
      />
      <TargetRing rect={rList} color={C.brand} frame={f} opacity={ease(f, 46, 62)} id="s4-list" />
      <TargetRing rect={rApprove} color={C.mint} frame={f} pad={10} opacity={ease(f, 100, 116)} id="s4-approve" />

      <Eyebrow box={{x: 100, y: 210, w: 470, h: 52}} text="特色 03 · 自主提案机制" color={C.mint} opacity={ease(f, 8, 24)} />
      <Headline box={{x: 100, y: 286}} lines={['AI 先提案，', '你点头才执行']} fontSize={76} opacity={ease(f, 14, 32)} />
      <Paragraph
        box={{x: 100, y: 500}}
        lines={['自主不等于放任。它会主动发现该做的事，', '但执行与否的决定权始终留在你手里。']}
        fontSize={28}
        opacity={ease(f, 24, 40)}
      />
      {[
        {t: '提案只进队列', d: '主动识别的改进建议先排队等你审，不擅自执行', c: C.brand},
        {t: '批准后按策略执行', d: '风险等级、来源与建议动作一清二楚再点批准', c: C.mint},
        {t: '拒绝或搁置零副作用', d: '不批准就什么都不做，不会偷偷跑掉', c: C.blue},
      ].map((s, i) => (
        <PointCard
          key={s.t}
          box={{x: 100, y: 688 + i * 224, w: 1220, h: 188}}
          title={s.t}
          desc={s.d}
          accent={s.c}
          opacity={ease(f, 34 + i * 20, 52 + i * 20)}
          translateY={(1 - ease(f, 34 + i * 20, 52 + i * 20)) * 32}
        />
      ))}
      <StatusPill
        box={{x: 100, y: 1390, w: 1220, h: 84}}
        text="✓ 提案已批准，按既定策略执行"
        color={C.mint}
        opacity={ease(f, clickT + 4, clickT + 18)}
      />
      <Cursor x={cx} y={cy} clickProgress={clickP} opacity={ease(f, 120, 134) * (1 - ease(f, 256, 274))} />
    </StageBg>
  );
};

/* ==================== S5 多 Agent 执行：轨道连线生长 + 面板裁切特写 ==================== */
const S5Agents: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 360) {
    const t = f - 360;
    const trackerBox = {x: 110, y: 280, w: 780, h: 1690};
    const treeBox = boxH(980, 270, 1690, DIM.execTree);
    const rRow = mapRect(treeBox, N.execRow);
    return (
      <StageBg glowPos="42% 52%" glowColor="rgba(91,157,255,0.18)">
        <CropWindow
          box={trackerBox}
          src="ui/task-running.png"
          dim={DIM.full}
          region={{x: 0.754, y: 0.035, w: 0.236, h: 0.94}}
          glow="rgba(155,145,247,0.24)"
          style={{
            opacity: ease(t, 0, 16),
            transform: `scale(${0.94 + 0.06 * ease(t, 0, 20)})`,
            transformOrigin: 'center center',
          }}
        />
        <div
          style={{
            position: 'absolute',
            left: 110,
            top: 208,
            fontSize: 30,
            fontWeight: 700,
            color: C.brandLight,
            whiteSpace: 'nowrap',
          }}
        >
          右侧执行追踪面板 · 放大特写
        </div>

        <BrowserCard
          box={treeBox}
          src="ui/v3-exec-tree-card.png"
          glow="rgba(91,157,255,0.28)"
          style={{
            opacity: ease(t, 8, 22),
            transform: `translateY(${(1 - spr(t, 8, 17, 120)) * 120}px)`,
          }}
        />
        <TargetRing rect={rRow} color={C.mint} frame={f} pad={8} opacity={ease(t, 40, 56)} id="s5-exec-row" />

        <Eyebrow box={{x: 2180, y: 250, w: 470, h: 52}} text="沙箱执行 · 真实工具链" color={C.mint} opacity={ease(t, 6, 20)} />
        <Headline
          box={{x: 2180, y: 324}}
          lines={['沙箱里跑的每一步，', '都是真工具真文件']}
          fontSize={68}
          opacity={ease(t, 12, 30)}
        />
        <Paragraph
          box={{x: 2180, y: 534}}
          lines={['不是只给你一段建议文字，而是真的去检索、', '读取、执行代码并写出可下载的产出文件。']}
          fontSize={28}
          opacity={ease(t, 22, 38)}
        />
        {[
          {t: '真实工具调用', d: '文件检索、表格读取、文档生成各司其职', c: C.brand},
          {t: '沙箱隔离运行', d: '代码在受控沙箱环境里执行，风险可控', c: C.blue},
          {t: '产出真实交付物', d: '直接生成 xlsx / docx 成品，可打开验收', c: C.mint},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 2180, y: 738 + i * 238, w: 1540, h: 198}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 34 + i * 20, 52 + i * 20)}
            translateY={(1 - ease(t, 34 + i * 20, 52 + i * 20)) * 32}
          />
        ))}
        <StatusPill
          box={{x: 2180, y: 1490, w: 1540, h: 76}}
          text="正在展示：代码执行中 · 沙箱内汇总生成《12月报销汇总.xlsx》"
          color={C.mint}
          opacity={ease(t, 56, 72)}
        />
      </StageBg>
    );
  }

  const box = boxW(90, 310, 2520, DIM.full);
  const nodes = [
    {x: 360, t: '检索票据'},
    {x: 1180, t: '交叉核对'},
    {x: 2000, t: '沙箱汇总'},
    {x: 2820, t: '生成简报'},
    {x: 3460, t: '定时提醒'},
  ];
  const drawLen = 3220;
  const drawn = drawLen * ease(f, 8, 88);
  return (
    <StageBg glowPos="32% 56%" glowColor="rgba(110,92,230,0.22)">
      {/* 顶部流程轨道 SVG 生长连线 */}
      <svg width="3840" height="2160" style={{position: 'absolute', left: 0, top: 0, pointerEvents: 'none'}}>
        <line x1="360" y1="222" x2="3460" y2="222" stroke="rgba(255,255,255,0.1)" strokeWidth="5" />
        <line
          x1="360"
          y1="222"
          x2={360 + drawn}
          y2="222"
          stroke="url(#s5grad)"
          strokeWidth="6"
          strokeLinecap="round"
        />
        <defs>
          <linearGradient id="s5grad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#5B9DFF" />
            <stop offset="50%" stopColor="#9B91F7" />
            <stop offset="100%" stopColor="#52C9A0" />
          </linearGradient>
        </defs>
      </svg>
      {nodes.map((n, i) => {
        const p = spr(f, 10 + i * 18, 15, 150);
        const lit = drawn >= n.x - 360 - 8;
        return (
          <div
            key={n.t}
            style={{
              position: 'absolute',
              left: n.x - 170,
              top: 188,
              width: 340,
              height: 68,
              borderRadius: 34,
              background: lit ? 'rgba(155,145,247,0.2)' : 'rgba(22,23,34,0.95)',
              border: `2px solid ${lit ? C.brand : 'rgba(255,255,255,0.18)'}`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 27,
              fontWeight: 700,
              color: lit ? '#F5F6FA' : C.text3,
              transform: `scale(${p})`,
              whiteSpace: 'nowrap',
            }}
          >
            {n.t}
          </div>
        );
      })}

      <BrowserCard box={box} src="ui/task-running.png" glow="rgba(155,145,247,0.28)" />
      <TargetRing
        rect={mapRect(box, N.runCenter)}
        color={C.brand}
        frame={f}
        opacity={ease(f, 24, 40) * (1 - ease(f, 138, 152))}
        id="s5-center"
      />
      <TargetRing rect={mapRect(box, N.runComposer)} color={C.mint} frame={f} opacity={ease(f, 146, 162)} id="s5-composer" />

      <Eyebrow box={{x: 2700, y: 330, w: 440, h: 52}} text="多 Agent 协同执行" opacity={ease(f, 14, 28)} />
      <Headline
        box={{x: 2700, y: 404}}
        lines={['多线同时推进，', '进展摊开给你看']}
        fontSize={64}
        opacity={ease(f, 20, 36)}
      />
      <PointCard
        box={{x: 2700, y: 622, w: 1040, h: 196}}
        title="多 Agent 并发"
        desc="多个角色一起干活，会话顶部标明并行状态"
        accent={C.brand}
        opacity={ease(f, 34, 52)}
        translateY={(1 - ease(f, 34, 52)) * 32}
      />
      <PointCard
        box={{x: 2700, y: 852, w: 1040, h: 196}}
        title="右侧追踪同步"
        desc="执行步骤、正在跑的任务和进度实时刷新"
        accent={C.blue}
        opacity={ease(f, 56, 74)}
        translateY={(1 - ease(f, 56, 74)) * 32}
      />
      <PointCard
        box={{x: 2700, y: 1082, w: 1040, h: 236}}
        title="随时可以插话接管"
        desc={['输入框一直在手边，运行中也能补充要求', '或调整方向，不必等它跑完再重来']}
        accent={C.mint}
        opacity={ease(f, 132, 150)}
        translateY={(1 - ease(f, 132, 150)) * 32}
      />
      <StatusPill
        box={{x: 2700, y: 1380, w: 1040, h: 76}}
        text="高亮输入区：支持运行中追问与接管"
        color={C.mint}
        opacity={ease(f, 152, 168)}
      />
    </StageBg>
  );
};

/* ================= S6 定时与交付：时间轴铺展 → 圆形揭幕网格 → 3D 生态穿梭 ================= */
const S6ScheduleDelivery: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 570) {
    const t = f - 570;
    const dayBox = boxW(140, 330, 1680, DIM.daymind);
    const dispBox = boxH(140, 980, 980, DIM.dispatch);
    return (
      <StageBg glowPos="62% 50%" glowColor="rgba(82,201,160,0.18)">
        <div style={{position: 'absolute', left: 140, top: 234, fontSize: 34, fontWeight: 700, color: C.mint, whiteSpace: 'nowrap', opacity: ease(t, 0, 14)}}>
          DayMind · 今日日程自动排入
        </div>
        <BrowserCard
          box={dayBox}
          src="ui/v3-daymind-section.png"
          glow="rgba(82,201,160,0.3)"
          style={{
            transform: `perspective(1400px) rotateY(${ease(t, 0, 24) * 0}deg) translateX(${(1 - ease(t, 0, 24)) * -220}px)`,
            opacity: ease(t, 0, 14),
          }}
        />
        <TargetRing rect={mapRect(dayBox, N.dmTaskRow)} color={C.mint} frame={f} pad={6} opacity={ease(t, 20, 34)} id="s6-dm-row" />

        <div style={{position: 'absolute', left: 140, top: 896, fontSize: 34, fontWeight: 700, color: C.brandLight, whiteSpace: 'nowrap', opacity: ease(t, 14, 28)}}>
          Kwey 知识库 · 成果自动归档
        </div>
        <BrowserCard
          box={dispBox}
          src="ui/v3-dispatch-section.png"
          glow="rgba(155,145,247,0.28)"
          style={{
            transform: `translateY(${(1 - spr(t, 14, 16, 120)) * 120}px)`,
            opacity: ease(t, 14, 28),
          }}
        />
        <TargetRing rect={mapRect(dispBox, N.dispatchRow)} color={C.brand} frame={f} pad={6} opacity={ease(t, 34, 48)} id="s6-dispatch-row" />

        <Eyebrow box={{x: 1980, y: 230, w: 470, h: 52}} text="生态联动 · DayMind 与 Kwey" color={C.mint} opacity={ease(t, 4, 20)} />
        <Headline
          box={{x: 1980, y: 304}}
          lines={['不只把活干完，', '还放进该去的地方']}
          fontSize={72}
          opacity={ease(t, 10, 28)}
        />
        <Paragraph
          box={{x: 1980, y: 504}}
          lines={['成果不只是躺在对话框里的一段话：文件、', '日程和笔记各归其位，之后随时找得到。']}
          fontSize={28}
          opacity={ease(t, 20, 36)}
        />
        {[
          {t: '文件落到产出目录', d: 'Excel 汇总表与 Word 说明可直接打开使用', c: C.blue},
          {t: '时间点写进 DayMind', d: '17:30 报销提醒已排进今日日程列表', c: C.mint},
          {t: '说明文档归档 Kwey', d: '《12月报销汇总说明.md》已归档可检索', c: C.brand},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 1980, y: 704 + i * 248, w: 1760, h: 206}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 30 + i * 22, 50 + i * 22)}
            translateY={(1 - ease(t, 30 + i * 22, 50 + i * 22)) * 36}
          />
        ))}
      </StageBg>
    );
  }

  if (f >= 300) {
    const t = f - 300;
    const rBox = boxW(110, 260, 2060, DIM.reports);
    const cBox = boxW(2300, 300, 1400, DIM.completion);
    const grow = ease(t, 0, 26);
    return (
      <StageBg glowPos="34% 46%" glowColor="rgba(91,157,255,0.18)">
        <BrowserCard
          box={rBox}
          src="ui/reports.png"
          glow="rgba(91,157,255,0.28)"
          style={{
            clipPath: `circle(${grow * 78}% at 44% 36%)`,
            transform: `scale(${0.96 + 0.04 * grow})`,
            transformOrigin: 'center center',
          }}
        />
        <TargetRing
          rect={mapRect(rBox, N.reportsFirstCard)}
          color={C.mint}
          frame={f}
          opacity={ease(t, 24, 40)}
          id="s6-report-card"
        />
        <div style={{position: 'absolute', left: 110, top: 174, fontSize: 32, fontWeight: 700, color: C.brandLight, whiteSpace: 'nowrap'}}>
          工作简报 · 竞品对比分析已完成
        </div>

        <div style={{position: 'absolute', left: 2300, top: 204, fontSize: 32, fontWeight: 700, color: C.mint, whiteSpace: 'nowrap'}}>
          任务完成 · 真实产出文件卡片
        </div>
        <BrowserCard
          box={cBox}
          src="ui/v3-completion-card.png"
          glow="rgba(82,201,160,0.28)"
          style={{
            opacity: ease(t, 10, 26),
            transform: `translateY(${(1 - spr(t, 10, 17, 120)) * 120}px)`,
          }}
        />
        <TargetRing
          rect={mapRect(cBox, N.compFirstFile)}
          color={C.mint}
          frame={f}
          opacity={ease(t, 36, 52)}
          id="s6-first-file"
        />
        <PointCard
          box={{x: 2300, y: 1120, w: 1400, h: 260}}
          title="交付的是成品文件"
          desc={['12月报销汇总.xlsx + 12月报销汇总说明.docx', '5 家竞品 Pro 套餐价格与权益对比已写入简报']}
          accent={C.mint}
          opacity={ease(t, 44, 62)}
          translateY={(1 - ease(t, 44, 62)) * 36}
        />
        <StatusPill
          box={{x: 2300, y: 1440, w: 1400, h: 76}}
          text="识别竞品 A 降价 15% 关键变化并给出建议"
          color={C.brandLight}
          bg="rgba(155,145,247,0.1)"
          opacity={ease(t, 70, 88)}
        />
      </StageBg>
    );
  }

  const box = boxW(110, 360, 2340, DIM.schedules);
  const ticks = [
    {x: 500, t: '09:00 读取日程', hot: false},
    {x: 1400, t: '09:30 自动触发', hot: true},
    {x: 2400, t: '17:30 到点提醒', hot: false},
    {x: 3300, t: '20:00 归档汇总', hot: false},
  ];
  return (
    <StageBg glowPos="32% 52%" glowColor="rgba(91,157,255,0.2)">
      <div style={{position: 'absolute', left: 200, top: 232, width: 3240, height: 6, borderRadius: 3, background: 'rgba(255,255,255,0.1)'}} />
      <div
        style={{
          position: 'absolute',
          left: 200,
          top: 232,
          width: 3240 * ease(f, 0, 48),
          height: 6,
          borderRadius: 3,
          background: 'linear-gradient(90deg, #5B9DFF, #9B91F7, #52C9A0)',
        }}
      />
      {ticks.map((tk, i) => (
        <div
          key={tk.t}
          style={{
            position: 'absolute',
            left: tk.x - 155,
            top: 204,
            width: 310,
            height: 62,
            borderRadius: 31,
            background: tk.hot ? 'rgba(82,201,160,0.2)' : 'rgba(24,26,38,0.95)',
            border: `2px solid ${tk.hot ? C.mint : 'rgba(255,255,255,0.16)'}`,
            color: tk.hot ? C.mint : C.text2,
            fontSize: 25,
            fontWeight: 700,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            transform: `scale(${spr(f, 6 + i * 10, 16, 140)})`,
            whiteSpace: 'nowrap',
          }}
        >
          {tk.t}
        </div>
      ))}

      <BrowserCard box={box} src="ui/schedules.png" glow="rgba(91,157,255,0.28)" />
      <TargetRing rect={mapRect(box, N.schedFirstRow)} color={C.brand} frame={f} pad={10} opacity={ease(f, 30, 46)} id="s6-sched-row" />
      <TargetRing
        rect={mapRect(box, N.schedTable)}
        color={C.mint}
        frame={f}
        pad={14}
        opacity={ease(f, 140, 156) * 0.5}
        id="s6-sched-table"
      />

      <Eyebrow box={{x: 2560, y: 350, w: 440, h: 52}} text="特色 05 · 定时自动执行" color={C.blue} opacity={ease(f, 10, 26)} />
      <Headline
        box={{x: 2560, y: 424}}
        lines={['到点自己干，', '不用人催']}
        fontSize={76}
        opacity={ease(f, 16, 34)}
      />
      <Paragraph
        box={{x: 2560, y: 642}}
        lines={['把重复发生的例行工作交给调度任务，', '到时间自动唤起对应 Agent 干活。']}
        fontSize={28}
        opacity={ease(f, 24, 40)}
      />
      {[
        {t: '任务：每日竞品与行业动态晨报', d: '汇总过去 24 小时竞品更新与政策变化', c: C.brand},
        {t: '执行 Agent：市场情报员', d: '交给专门的角色按既定口径整理', c: C.blue},
        {t: '调度规则：每天 09:30', d: '启用态清晰可见，运行次数可追溯', c: C.mint},
      ].map((s, i) => (
        <PointCard
          key={s.t}
          box={{x: 2560, y: 828 + i * 236, w: 1160, h: 196}}
          title={s.t}
          desc={s.d}
          accent={s.c}
          opacity={ease(f, 38 + i * 20, 56 + i * 20)}
          translateY={(1 - ease(f, 38 + i * 20, 56 + i * 20)) * 32}
        />
      ))}
    </StageBg>
  );
};

/* ================ S7 记忆与陪伴：洗牌扇形 + 立绘破框打字机 + 马赛克环绕 ================ */
const S7MemoryPet: React.FC = () => {
  const f = useCurrentFrame();
  if (f >= 510) {
    const t = f - 510;
    const shots = [
      'ui/workbench-home.png',
      'ui/voice-capture.png',
      'ui/v3-dialog-plan-full.png',
      'ui/v3-inline-approval-card.png',
      'ui/autonomy-inbox.png',
      'ui/task-running.png',
      'ui/reports.png',
      'ui/schedules.png',
    ];
    const pos = [
      {x: 110, y: 190},
      {x: 110, y: 748},
      {x: 110, y: 1306},
      {x: 2810, y: 190},
      {x: 2810, y: 748},
      {x: 2810, y: 1306},
    ];
    return (
      <StageBg glowPos="50% 50%" glowColor="rgba(110,92,230,0.3)">
        {shots.slice(0, 6).map((src, i) => {
          const dim = i === 1 ? DIM.voicePanel : i === 3 ? DIM.inlineApproval : i === 4 ? DIM.autonomy : DIM.full;
          const b = boxW(pos[i].x, pos[i].y, 920, dim);
          const p = spr(t, i * 7, 17, 110);
          return (
            <div
              key={src}
              style={{
                position: 'absolute',
                left: b.x + (i < 3 ? -1 : 1) * (1 - p) * 320,
                top: b.y + (1 - p) * 60,
                width: b.w,
                height: b.h,
                borderRadius: 20,
                overflow: 'hidden',
                border: '1.5px solid rgba(255,255,255,0.16)',
                boxShadow: '0 24px 60px rgba(0,0,0,0.55)',
                opacity: clamp01(p * 1.4) * 0.88,
                background: '#13141D',
              }}
            >
              <Img src={staticFile(src)} style={{width: '100%', height: '100%', display: 'block'}} />
            </div>
          );
        })}
        <Eyebrow box={{x: 1530, y: 552, w: 780, h: 66}} text="Verbot 沃博特" opacity={ease(t, 10, 24)} />
        <Headline
          box={{x: 1120, y: 664, w: 1600}}
          lines={['把下一件事，交给 Verbot。']}
          fontSize={72}
          align="center"
          opacity={ease(t, 16, 34)}
        />
        <Paragraph
          box={{x: 1120, y: 798, w: 1600}}
          lines={['从一句话开始，到成品交付为止']}
          fontSize={32}
          opacity={ease(t, 26, 42)}
        />
        {['语音 · 计划 · 审批', '多 Agent · 沙箱执行', '定时简报 · 长期记忆', '日程笔记 · 桌面陪伴'].map((c, i) => {
          const col = i % 2;
          const row = Math.floor(i / 2);
          return (
            <div
              key={c}
              style={{
                position: 'absolute',
                left: 1120 + col * 840,
                top: 968 + row * 96,
                width: 760,
                height: 72,
                borderRadius: 18,
                background: 'rgba(155,145,247,0.12)',
                border: '1.5px solid rgba(155,145,247,0.4)',
                color: '#ECE9FF',
                fontSize: 27,
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                opacity: ease(t, 40 + i * 10, 56 + i * 10),
              }}
            >
              {c}
            </div>
          );
        })}
        <Paragraph
          box={{x: 1120, y: 1220, w: 1600}}
          lines={['以上画面均来自 Verbot 真实前端界面']}
          fontSize={25}
          color={C.text3}
          opacity={ease(t, 76, 94)}
        />
      </StageBg>
    );
  }

  if (f >= 300) {
    const t = f - 300;
    const petBox = boxH(2260, 136, 1904, DIM.pet);
    const bubble = mapRect(petBox, N.petBubble);
    const fullText = '报销表做好了，共 24 笔 ¥18,640。周五 17:30 我提醒你交。';
    const chars = Math.floor(clamp01((t - 8) / 72) * fullText.length);
    const shown = fullText.slice(0, chars);
    const floatY = Math.sin(t * 0.07) * 10;
    const pop = spr(t, 0, 14, 120);
    return (
      <StageBg glowPos="74% 55%" glowColor="rgba(110,92,230,0.3)">
        <div
          style={{
            position: 'absolute',
            left: petBox.x - 90,
            top: petBox.y + 60,
            width: petBox.w + 180,
            height: petBox.h - 100,
            borderRadius: '50%',
            background: 'radial-gradient(circle, rgba(155,145,247,0.26) 0%, rgba(155,145,247,0) 68%)',
            opacity: ease(t, 0, 24),
          }}
        />
        <div
          style={{
            position: 'absolute',
            left: petBox.x,
            top: petBox.y + floatY,
            width: petBox.w,
            height: petBox.h,
            transform: `scale(${0.68 + 0.32 * pop})`,
            transformOrigin: 'center 75%',
          }}
        >
          <Img src={staticFile('ui/v3-pet-deliver.png')} style={{width: '100%', height: '100%', display: 'block'}} />
        </div>
        <TargetRing
          rect={{...bubble, y: bubble.y + floatY}}
          color={C.mint}
          frame={f}
          pad={8}
          opacity={ease(t, 36, 52)}
          id="s7-pet-bubble"
        />

        <Eyebrow box={{x: 120, y: 240, w: 470, h: 52}} text="桌面陪伴 · 主动交付" color={C.mint} opacity={ease(t, 4, 20)} />
        <Headline
          box={{x: 120, y: 314}}
          lines={['不在页面上守着，', '它也会来告诉你']}
          fontSize={70}
          opacity={ease(t, 10, 28)}
        />
        <div
          style={{
            position: 'absolute',
            left: 120,
            top: 560,
            width: 1920,
            height: 300,
            borderRadius: 28,
            background: 'linear-gradient(135deg, rgba(82,201,160,0.14), rgba(155,145,247,0.12))',
            border: '2px solid rgba(82,201,160,0.45)',
            padding: '44px 50px',
            boxSizing: 'border-box',
            boxShadow: '0 30px 70px rgba(0,0,0,0.42)',
            opacity: ease(t, 4, 16),
          }}
        >
          <div style={{fontSize: 54, fontWeight: 700, color: '#F5F6FA', lineHeight: 1.42, height: 170}}>
            {shown}
            <span style={{opacity: Math.sin(t * 0.35) > 0 ? 1 : 0, color: C.mint}}>▍</span>
          </div>
        </div>
        {[
          {t: '桌面常驻悬浮', d: '不用切回主窗口也能看到助手状态', c: C.brand},
          {t: '完成主动告知', d: '文件做好、任务跑完第一时间通知你', c: C.mint},
          {t: '到点提醒不忘', d: '答应过你的截止时间，到点准时提醒', c: C.blue},
        ].map((s, i) => (
          <PointCard
            key={s.t}
            box={{x: 120 + i * 650, y: 960, w: 610, h: 212}}
            title={s.t}
            desc={s.d}
            accent={s.c}
            opacity={ease(t, 40 + i * 14, 58 + i * 14)}
            translateY={(1 - ease(t, 40 + i * 14, 58 + i * 14)) * 34}
          />
        ))}
        <StatusPill
          box={{x: 120, y: 1270, w: 1920, h: 80}}
          text="气泡文案来自真实桌宠前端 PetWindow"
          color={C.brandLight}
          bg="rgba(155,145,247,0.1)"
          opacity={ease(t, 76, 94)}
        />
      </StageBg>
    );
  }

  const memBox = boxW(1360, 264, 2320, DIM.memory);
  const p = spr(f, 0, 18, 110);
  return (
    <StageBg glowPos="68% 52%" glowColor="rgba(155,145,247,0.22)">
      {/* 洗牌式层叠底卡 */}
      {[
        {rot: -5, dx: -34, dy: 16},
        {rot: 4.5, dx: 34, dy: 12},
      ].map((s, i) => {
        const fan = ease(f, 10, 36);
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: memBox.x + s.dx * fan,
              top: memBox.y + s.dy * fan,
              width: memBox.w,
              height: memBox.h,
              borderRadius: 26,
              background: 'rgba(24,26,38,0.85)',
              border: '1.5px solid rgba(155,145,247,0.2)',
              transform: `rotate(${s.rot * fan}deg)`,
              transformOrigin: 'center center',
            }}
          />
        );
      })}
      <BrowserCard
        box={memBox}
        src="ui/memory.png"
        glow="rgba(155,145,247,0.3)"
        style={{
          opacity: clamp01(p * 1.5),
          transform: `translateY(${(1 - p) * 80}px)`,
        }}
      />

      <Eyebrow box={{x: 100, y: 220, w: 500, h: 52}} text="特色 06 · 长期记忆可审核" opacity={ease(f, 8, 24)} />
      <Headline
        box={{x: 100, y: 294}}
        lines={['越用越懂你，', '新记忆要你点头']}
        fontSize={70}
        opacity={ease(f, 14, 32)}
      />
      <Paragraph
        box={{x: 100, y: 504}}
        lines={['它会记住你的偏好与项目背景，但新沉淀的', '记忆会进入待审核区，由你把关后再入库。']}
        fontSize={27}
        opacity={ease(f, 22, 38)}
      />
      {[
        {num: '6 条', label: '共享长期记忆 · 团队与项目共识已沉淀', c: C.brand},
        {num: '1 条', label: '待审核记忆 · 等你确认后正式生效', c: C.amber},
        {num: '1 条', label: '私有长期记忆 · 只属于你的个人习惯', c: C.mint},
      ].map((s, i) => {
        const e = spr(f, 28 + i * 22, 15, 120);
        return (
          <div
            key={s.label}
            style={{
              position: 'absolute',
              left: 100,
              top: 730 + i * 258,
              width: 1140,
              height: 216,
              borderRadius: 24,
              background: 'rgba(25,27,40,0.95)',
              border: `1.5px solid ${s.c}66`,
              padding: '30px 36px',
              boxSizing: 'border-box',
              transform: `translateY(${(1 - e) * 60}px) rotate(${(1 - e) * (i === 1 ? 4 : -4)}deg)`,
              opacity: clamp01(e * 1.4),
              boxShadow: `0 24px 56px rgba(0,0,0,0.4), 0 0 40px ${s.c}18`,
            }}
          >
            <div style={{fontSize: 64, fontWeight: 800, color: s.c, fontFamily: FONT_MONO, lineHeight: 1.05}}>{s.num}</div>
            <div style={{marginTop: 20, fontSize: 27, color: '#F2F3FA', whiteSpace: 'nowrap'}}>{s.label}</div>
          </div>
        );
      })}
    </StageBg>
  );
};

/* ================================== 主合成 ================================== */

export const RealUiV4: React.FC = () => {
  const frame = useCurrentFrame();
  const {width} = useVideoConfig();
  const scale = width / 3840;
  const allCuts = [
    264,
    480,
    450 + 480,
    1200,
    456 + 1200,
    1860,
    360 + 1860,
    2700,
    330 + 2700,
    3300,
    360 + 3300,
    3960,
    300 + 3960,
    570 + 3960,
    4740,
    300 + 4740,
    510 + 4740,
  ];
  return (
    <AbsoluteFill style={{background: '#07080D', overflow: 'hidden'}}>
      <Audio src={staticFile('audio/soundtrack-v4.wav')} />
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 0,
          width: 3840,
          height: 2160,
          transform: `scale(${scale})`,
          transformOrigin: '0 0',
        }}
      >
        <Sequence from={0} durationInFrames={480}>
          <S0Overview />
        </Sequence>
        <Sequence from={480} durationInFrames={720}>
          <S1Voice />
        </Sequence>
        <Sequence from={1200} durationInFrames={660}>
          <S2Plan />
        </Sequence>
        <Sequence from={1860} durationInFrames={840}>
          <S3Approval />
        </Sequence>
        <Sequence from={2700} durationInFrames={600}>
          <S4Autonomy />
        </Sequence>
        <Sequence from={3300} durationInFrames={660}>
          <S5Agents />
        </Sequence>
        <Sequence from={3960} durationInFrames={780}>
          <S6ScheduleDelivery />
        </Sequence>
        <Sequence from={4740} durationInFrames={660}>
          <S7MemoryPet />
        </Sequence>
        <CutSweep frame={frame} cuts={allCuts} />
        <Hud frame={frame} />
      </div>
    </AbsoluteFill>
  );
};

export default RealUiV4;
