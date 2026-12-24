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
export const TOTAL_FRAMES = 1620; // 27.0s @ 60fps

type Box = {x: number; y: number; w: number; h: number};
type Norm = {x: number; y: number; w: number; h: number};

// 所有素材的归一化坐标直接取自 Playwright 真实 DOM 截图测量结果（ui-v3-*.json）
const NORM = {
  voiceCapture: {x: 0.6383, y: 0.8451, w: 0.3409, h: 0.1548},
  voiceTimer: {x: 0.8664, y: 0.0778, w: 0.1138, h: 0.1387},
  voiceText: {x: 0.0199, y: 0.726, w: 0.9603, h: 0.1962},
  planSteps: {x: 0.3438, y: 0.242, w: 0.3125, h: 0.2805},
  planConfirmBtn: {x: 0.6104, y: 0.6224, w: 0.0458, h: 0.0296},
  inlineAllowBtn: {x: 0.0524, y: 0.7751, w: 0.0878, h: 0.0684},
  inlineDenyBtn: {x: 0.2793, y: 0.7751, w: 0.0585, h: 0.0684},
  permAllowBtn: {x: 0.0679, y: 0.7749, w: 0.1286, h: 0.0511},
  permDenyBtn: {x: 0.4, y: 0.7749, w: 0.0857, h: 0.0511},
  permCommand: {x: 0.3125, y: 0.4593, w: 0.5964, h: 0.1058},
  completionFirstFile: {x: 0.0256, y: 0.3864, w: 0.9488, h: 0.0749},
  daymindTaskRow: {x: 0, y: 0.8189, w: 1, h: 0.1811},
  dispatchItem: {x: 0, y: 0.7865, w: 1, h: 0.2135},
  petBubble: {x: 0.1932, y: 0.9359, w: 0.6061, h: 0.053},
};

function mapRect(box: Box, n: Norm): Box {
  return {x: box.x + n.x * box.w, y: box.y + n.y * box.h, w: n.w * box.w, h: n.h * box.h};
}
function center(b: Box): {x: number; y: number} {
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
function fadeWindow(frame: number, start: number, fadeIn = 10, fadeOut = 10, dur = 200) {
  const a = ease(frame, start, start + fadeIn);
  const b = 1 - ease(frame, start + dur - fadeOut, start + dur);
  return Math.min(a, b);
}

const CHAPTERS = [
  {label: '语音唤醒', start: 0, dur: 264},
  {label: '计划确认', start: 264, dur: 276},
  {label: '安全审批', start: 540, dur: 312},
  {label: '沙箱执行', start: 852, dur: 252},
  {label: '生态交付', start: 1104, dur: 300},
  {label: '桌面陪伴', start: 1404, dur: 216},
];

const ChromeBar: React.FC<{title: string}> = ({title}) => (
  <div
    style={{
      height: 44,
      width: '100%',
      background: 'linear-gradient(180deg, #202130 0%, #181924 100%)',
      borderBottom: '1px solid rgba(255,255,255,0.08)',
      display: 'flex',
      alignItems: 'center',
      paddingLeft: 22,
      gap: 10,
      borderTopLeftRadius: 28,
      borderTopRightRadius: 28,
      boxSizing: 'border-box',
    }}
  >
    <span style={{width: 13, height: 13, borderRadius: 99, background: '#F07878'}} />
    <span style={{width: 13, height: 13, borderRadius: 99, background: '#EAB66B'}} />
    <span style={{width: 13, height: 13, borderRadius: 99, background: '#52C9A0'}} />
    <div
      style={{
        marginLeft: 22,
        height: 28,
        padding: '0 18px',
        borderRadius: 8,
        background: 'rgba(255,255,255,0.05)',
        color: C.text3,
        fontSize: 18,
        display: 'flex',
        alignItems: 'center',
        fontFamily: FONT_CN,
      }}
    >
      {title}
    </div>
  </div>
);

const CardFrame: React.FC<{
  box: Box;
  src: string;
  radius?: number;
  opacity?: number;
  scale?: number;
  glow?: string;
  children?: React.ReactNode;
  id?: string;
}> = ({box, src, radius = 26, opacity = 1, scale = 1, glow = 'rgba(155,145,247,0.28)', children, id}) => (
  <div
    data-card-id={id}
    style={{
      position: 'absolute',
      left: box.x,
      top: box.y,
      width: box.w,
      height: box.h,
      opacity,
      transform: `scale(${scale})`,
      transformOrigin: 'center center',
      borderRadius: radius,
      background: '#13141D',
      border: '1.5px solid rgba(255,255,255,0.13)',
      boxShadow: `0 36px 90px rgba(0,0,0,0.55), 0 0 0 1px rgba(0,0,0,0.4), 0 0 80px ${glow}`,
      overflow: 'visible',
    }}
  >
    <div style={{position: 'absolute', inset: 0, borderRadius: radius, overflow: 'hidden'}}>
      <Img src={staticFile(src)} style={{width: '100%', height: '100%', display: 'block'}} />
    </div>
    {children}
  </div>
);

const TargetRing: React.FC<{
  rect: Box;
  color?: string;
  pad?: number;
  opacity?: number;
  pulse?: boolean;
  frame: number;
  label?: string;
  labelPos?: {x: number; y: number};
  labelColor?: string;
  id?: string;
}> = ({rect, color = C.brand, pad = 10, opacity = 1, pulse = true, frame, label, labelPos, labelColor, id}) => {
  const pulseVal = pulse ? 0.72 + 0.28 * Math.sin(frame * 0.16) : 1;
  return (
    <>
      <div
        data-ring-for={id || 'ring'}
        style={{
          position: 'absolute',
          left: rect.x - pad,
          top: rect.y - pad,
          width: rect.w + pad * 2,
          height: rect.h + pad * 2,
          borderRadius: 14,
          border: `3.5px solid ${color}`,
          boxShadow: `0 0 ${28 * pulseVal}px ${color}88, inset 0 0 ${18 * pulseVal}px ${color}40`,
          opacity,
          boxSizing: 'border-box',
          pointerEvents: 'none',
        }}
      />
      {label && labelPos && (
        <div
          data-callout-id={label}
          style={{
            position: 'absolute',
            left: labelPos.x,
            top: labelPos.y,
            padding: '12px 24px',
            borderRadius: 999,
            background: 'rgba(13,14,22,0.96)',
            border: `2px solid ${labelColor || color}`,
            color: C.text1,
            fontSize: 27,
            fontWeight: 600,
            fontFamily: FONT_CN,
            boxShadow: '0 14px 36px rgba(0,0,0,0.5)',
            opacity,
            whiteSpace: 'nowrap',
            zIndex: 20,
          }}
        >
          {label}
        </div>
      )}
    </>
  );
};

const Cursor: React.FC<{
  points: Array<{f: number; x: number; y: number}>;
  clickFrame: number;
  frame: number;
  opacity?: number;
}> = ({points, clickFrame, frame, opacity = 1}) => {
  let pos = {x: points[0].x, y: points[0].y};
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    if (frame >= a.f && frame <= b.f) {
      const t = clamp01((frame - a.f) / Math.max(1, b.f - a.f));
      const e = Easing.bezier(0.22, 1, 0.36, 1)(t);
      pos = {x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e};
      break;
    }
    if (frame > b.f) pos = {x: b.x, y: b.y};
  }
  const dt = frame - clickFrame;
  const pressScale = dt >= -2 && dt <= 10 ? (dt <= 2 ? 1 - (dt + 2) * 0.05 : 0.8 + (dt - 2) * 0.025) : 1;
  const rippleT = dt >= 0 && dt <= 26 ? dt / 26 : -1;
  return (
    <div style={{position: 'absolute', left: 0, top: 0, opacity, zIndex: 50, pointerEvents: 'none'}}>
      {rippleT >= 0 && (
        <div
          style={{
            position: 'absolute',
            left: pos.x - 70,
            top: pos.y - 70,
            width: 140,
            height: 140,
            borderRadius: 99,
            border: `4px solid ${C.brandLight}`,
            background: `rgba(155,145,247,${0.22 * (1 - rippleT)})`,
            transform: `scale(${0.3 + rippleT * 1.3})`,
            opacity: 1 - rippleT,
          }}
        />
      )}
      <svg
        width={62}
        height={62}
        viewBox="0 0 48 48"
        style={{
          position: 'absolute',
          left: pos.x - 4,
          top: pos.y - 4,
          transform: `scale(${pressScale})`,
          transformOrigin: '4px 4px',
          filter: 'drop-shadow(0 8px 16px rgba(0,0,0,0.65))',
        }}
      >
        <path
          d="M6 3 L6 37 L15.5 28.5 L22.5 43 L28.5 40 L21.5 25.5 L34 25.5 Z"
          fill="#FFFFFF"
          stroke="#151622"
          strokeWidth={2.8}
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
};

const GlassCallout: React.FC<{
  box: Box;
  tag: string;
  title: string | string[];
  lines?: string[];
  accent?: string;
  opacity?: number;
  titleSize?: number;
  bodySize?: number;
  tagBg?: string;
  children?: React.ReactNode;
  id?: string;
}> = ({box, tag, title, lines = [], accent = C.brand, opacity = 1, titleSize = 64, bodySize = 31, tagBg, children, id}) => {
  const titles = Array.isArray(title) ? title : [title];
  return (
    <div
      data-callout-id={id || tag}
      style={{
        position: 'absolute',
        left: box.x,
        top: box.y,
        width: box.w,
        height: box.h,
        boxSizing: 'border-box',
        borderRadius: 30,
        padding: '36px 42px',
        background: 'linear-gradient(150deg, rgba(28,29,44,0.96) 0%, rgba(16,17,26,0.97) 100%)',
        border: `1.5px solid rgba(255,255,255,0.12)`,
        boxShadow: `0 28px 70px rgba(0,0,0,0.5), 0 0 50px ${accent}22`,
        opacity,
        fontFamily: FONT_CN,
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          padding: '8px 20px',
          borderRadius: 999,
          fontSize: 24,
          fontWeight: 600,
          color: accent,
          background: tagBg || `${accent}1F`,
          border: `1px solid ${accent}55`,
          marginBottom: 24,
        }}
      >
        {tag}
      </div>
      <div style={{fontSize: titleSize, fontWeight: 700, lineHeight: 1.28, color: C.text1, letterSpacing: 0.5}}>
        {titles.map((t, i) => (
          <div key={i}>{t}</div>
        ))}
      </div>
      {lines.length > 0 && (
        <div style={{marginTop: 26, display: 'flex', flexDirection: 'column', gap: 14}}>
          {lines.map((ln, i) => (
            <div key={i} style={{fontSize: bodySize, color: C.text2, lineHeight: 1.45, display: 'flex', alignItems: 'center', gap: 14}}>
              <span style={{width: 8, height: 8, borderRadius: 8, background: accent, flexShrink: 0}} />
              <span>{ln}</span>
            </div>
          ))}
        </div>
      )}
      {children}
    </div>
  );
};

const PillRow: React.FC<{
  x: number;
  y: number;
  w?: number;
  title: string;
  desc?: string;
  accent: string;
  opacity?: number;
  rightTag?: string;
}> = ({x, y, w = 1240, title, desc, accent, opacity = 1, rightTag}) => (
  <div
    style={{
      position: 'absolute',
      left: x,
      top: y,
      width: w,
      height: 104,
      boxSizing: 'border-box',
      borderRadius: 22,
      padding: '0 30px',
      background: 'rgba(255,255,255,0.04)',
      border: `1.5px solid ${accent}44`,
      display: 'flex',
      alignItems: 'center',
      gap: 22,
      opacity,
      fontFamily: FONT_CN,
    }}
  >
    <span style={{width: 14, height: 14, borderRadius: 99, background: accent, boxShadow: `0 0 18px ${accent}`}} />
    <div style={{flex: 1}}>
      <div style={{fontSize: 31, fontWeight: 700, color: C.text1}}>{title}</div>
      {desc && <div style={{fontSize: 24, color: C.text3, marginTop: 4}}>{desc}</div>}
    </div>
    {rightTag && (
      <span style={{fontSize: 23, fontWeight: 600, color: accent, padding: '6px 16px', borderRadius: 99, background: `${accent}1A`}}>
        {rightTag}
      </span>
    )}
  </div>
);

const SceneStage: React.FC<{children: React.ReactNode; frame: number; glowPos?: string; glowColor?: string}> = ({
  children,
  frame,
  glowPos = '75% 45%',
  glowColor = 'rgba(110,92,230,0.22)',
}) => {
  const enter = ease(frame, 0, 12);
  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(ellipse 65% 70% at ${glowPos}, ${glowColor} 0%, rgba(10,11,18,0) 72%), linear-gradient(160deg, #0B0C14 0%, #07080D 100%)`,
        fontFamily: FONT_CN,
        overflow: 'hidden',
      }}
    >
      {/* 细腻网格底纹 */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          opacity: 0.22,
          backgroundImage:
            'linear-gradient(rgba(255,255,255,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px)',
          backgroundSize: '80px 80px',
        }}
      />
      <div
        style={{
          position: 'absolute',
          inset: 0,
          opacity: enter,
          transform: `scale(${1.014 - 0.014 * enter})`,
          transformOrigin: 'center center',
        }}
      >
        {children}
      </div>
    </AbsoluteFill>
  );
};

/* ---------------------------------- S1 语音唤醒 ---------------------------------- */
const S1Voice: React.FC = () => {
  const frame = useCurrentFrame();
  const shotBox: Box = {x: 1600, y: 388, w: 2120, h: 1192.5}; // 精确 16:9
  const capBox: Box = {x: 1760, y: 1636, w: 1580, h: 403}; // 1309:334 ≈ 3.916
  const capPop = spring({frame: frame - 40, fps: FPS, config: {damping: 18, stiffness: 120, mass: 0.9}});
  const shotScale = interpolate(frame, [0, 140], [1, 1.035], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <SceneStage frame={frame} glowPos="78% 52%" glowColor="rgba(110,92,230,0.24)">
      {/* 左侧文案 */}
      <div style={{position: 'absolute', left: 150, top: 360, display: 'inline-flex', padding: '10px 24px', borderRadius: 999, background: `${C.brand}24`, border: `1.5px solid ${C.brand}66`, color: C.brandLight, fontSize: 27, fontWeight: 600, opacity: ease(frame, 2, 20)}}>
        特色 01 · 语音交互入口
      </div>
      <div style={{position: 'absolute', left: 150, top: 462, fontSize: 118, fontWeight: 700, lineHeight: 1.22, color: C.text1, letterSpacing: 1, opacity: ease(frame, 6, 26), transform: `translateY(${(1 - ease(frame, 6, 26)) * 28}px)`}}>
        <div>一句话，</div>
        <div>让助手开始干活</div>
      </div>
      <div style={{position: 'absolute', left: 150, top: 792, width: 1300, fontSize: 39, lineHeight: 1.55, color: C.text2, opacity: ease(frame, 14, 34)}}>
        不用切窗口，也不用敲键盘。说出唤醒词「你好沃博特」，接下来直接交代任务。
      </div>
      <PillRow x={150} y={1050} w={1310} accent={C.brand} title="本地常驻语音唤醒" desc="「你好沃博特」随时响应，支持本地 KWS 与云端 ASR 回退" opacity={ease(frame, 22, 42)} />
      <PillRow x={150} y={1174} w={1310} accent={C.blue} title="边说边出字，实时看得见" desc="指令识别结果实时回显，不必盲等转写完成" opacity={ease(frame, 34, 54)} />
      <PillRow x={150} y={1298} w={1310} accent={C.mint} title="停顿自动收口，直达任务" desc="最长 12 秒单轮收音 · 停顿约 0.9 秒自动提交给 Agent" opacity={ease(frame, 46, 66)} />

      {/* 右侧真实语音页窗口 */}
      <div
        data-card-id="s1-voice-window"
        style={{
          position: 'absolute',
          left: 1600,
          top: 340,
          width: 2120,
          height: 44 + 1192.5,
          borderRadius: 28,
          overflow: 'hidden',
          border: '1.5px solid rgba(255,255,255,0.13)',
          boxShadow: '0 36px 90px rgba(0,0,0,0.55)',
          opacity: ease(frame, 4, 22),
        }}
      >
        <ChromeBar title="Verbot 桌面语音助手 · 语音页" />
        <div style={{position: 'absolute', left: 0, top: 44, width: 2120, height: 1192.5, overflow: 'hidden'}}>
          <Img
            src={staticFile('ui/v3-voice-full.png')}
            style={{
              width: '100%',
              height: '100%',
              display: 'block',
              transform: `scale(${shotScale})`,
              transformOrigin: '80% 88%',
            }}
          />
        </div>
        <TargetRing
          id="s1-capture-ring"
          rect={mapRect(shotBox, NORM.voiceCapture)}
          color={C.brand}
          frame={frame}
          opacity={ease(frame, 20, 38)}
          pad={12}
        />
      </div>

      {/* 收音卡拉出放大 */}
      <div
        data-card-id="s1-voice-capture-card"
        style={{
          position: 'absolute',
          left: capBox.x,
          top: capBox.y,
          width: capBox.w,
          height: capBox.h,
          transform: `translateY(${(1 - capPop) * 120}px) scale(${0.9 + 0.1 * capPop})`,
          transformOrigin: 'top center',
          opacity: capPop,
        }}
      >
        <CardFrame box={{x: 0, y: 0, w: capBox.w, h: capBox.h}} src="ui/v3-voice-capture-card.png" glow="rgba(82,201,160,0.25)" radius={24}>
          <TargetRing id="s1-timer-ring" rect={mapRect({x: 0, y: 0, w: capBox.w, h: capBox.h}, NORM.voiceTimer)} color={C.amber} frame={frame} opacity={ease(frame, 60, 76)} pad={8} />
          <TargetRing id="s1-text-ring" rect={mapRect({x: 0, y: 0, w: capBox.w, h: capBox.h}, NORM.voiceText)} color={C.brand} frame={frame} opacity={ease(frame, 86, 104)} pad={10} />
          <div data-callout-id="s1-timer-tag" style={{position: 'absolute', left: 1060, top: 14, padding: '10px 20px', borderRadius: 999, background: 'rgba(13,14,22,0.95)', border: `1.5px solid ${C.amber}`, color: C.amber, fontSize: 25, fontWeight: 600, opacity: ease(frame, 64, 82)}}>
            录音时长实时可见
          </div>
        </CardFrame>
      </div>
      <div style={{position: 'absolute', left: 1760, top: 1572, fontSize: 26, color: C.text3, opacity: ease(frame, 48, 68)}}>
        真实界面特写 · 唤醒后指令收音与倒计时
      </div>
    </SceneStage>
  );
};

/* ---------------------------------- S2 计划确认 ---------------------------------- */
const S2Plan: React.FC = () => {
  const frame = useCurrentFrame();
  // 3840:2160 原图以 3240x1822.5 置入
  const shotBox: Box = {x: 300, y: 194, w: 3240, h: 1822.5};
  const btnCenter = center(mapRect(shotBox, NORM.planConfirmBtn));
  const afterClick = frame >= 205;
  return (
    <SceneStage frame={frame} glowPos="50% 48%" glowColor="rgba(110,92,230,0.18)">
      <div
        style={{
          position: 'absolute',
          left: 300,
          top: 150,
          width: 3240,
          height: 44 + 1822.5,
          borderRadius: 28,
          overflow: 'hidden',
          border: '1.5px solid rgba(255,255,255,0.14)',
          boxShadow: '0 40px 110px rgba(0,0,0,0.65)',
          opacity: ease(frame, 0, 16),
        }}
      >
        <ChromeBar title="Verbot 工作台 · 需要我 / Plan 计划确认" />
        <div style={{position: 'absolute', left: 0, top: 44, width: 3240, height: 1822.5}}>
          <Img src={staticFile('ui/v3-dialog-plan-full.png')} style={{width: '100%', height: '100%', display: 'block'}} />
        </div>
      </div>

      {/* 弹窗外两侧的说明卡片（绝不遮挡弹窗主体） */}
      <GlassCallout
        id="s2-left-callout"
        box={{x: 60, y: 430, w: 1180, h: 500}}
        tag="特色 02 · Plan 模式会签"
        title={['先看计划，', '你点头才动手']}
        accent={C.brand}
        opacity={ease(frame, 8, 28)}
        titleSize={74}
        lines={['复杂任务先拆解为清晰步骤', '确认后才进入工具执行阶段', '不合适可继续调整或取消']}
      />

      <GlassCallout
        id="s2-right-callout"
        box={{x: 2660, y: 500, w: 1120, h: 590}}
        tag="本次报销整理任务 · 4 步计划"
        title="执行路径一目了然"
        accent={C.blue}
        opacity={ease(frame, 22, 42)}
        titleSize={50}
      >
        <div style={{marginTop: 24, display: 'flex', flexDirection: 'column', gap: 18}}>
          {[
            ['01', '检索桌面「报销单_12月」票据文件'],
            ['02', '读取 PDF / 图片票据并核对金额'],
            ['03', '沙箱汇总生成报销表 Excel 与说明'],
            ['04', '创建周五 17:30 提交周报日程提醒'],
          ].map(([num, text], i) => (
            <div key={num} style={{display: 'flex', alignItems: 'center', gap: 18, opacity: ease(frame, 36 + i * 10, 56 + i * 10)}}>
              <span style={{width: 52, height: 52, borderRadius: 12, background: `${C.blue}22`, color: C.blue, fontFamily: FONT_MONO, fontSize: 24, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                {num}
              </span>
              <span style={{fontSize: 29, color: C.text1, fontWeight: 500}}>{text}</span>
            </div>
          ))}
        </div>
      </GlassCallout>

      <TargetRing
        id="s2-steps-ring"
        rect={mapRect(shotBox, NORM.planSteps)}
        color={C.brand}
        frame={frame}
        opacity={ease(frame, 18, 36) * (1 - ease(frame, 200, 220))}
        pad={12}
      />
      <TargetRing
        id="s2-btn-ring"
        rect={mapRect(shotBox, NORM.planConfirmBtn)}
        color={afterClick ? C.mint : C.brand}
        frame={frame}
        opacity={ease(frame, 150, 170)}
        pad={10}
      />

      <Cursor
        frame={frame}
        clickFrame={205}
        opacity={1 - ease(frame, 224, 244)}
        points={[
          {f: 40, x: 1850, y: 1720},
          {f: 165, x: 1950, y: 1560},
          {f: 198, x: btnCenter.x, y: btnCenter.y},
        ]}
      />

      {afterClick && (
        <div
          data-callout-id="s2-confirmed-pill"
          style={{
            position: 'absolute',
            left: 2530,
            top: 1310,
            padding: '18px 34px',
            borderRadius: 999,
            background: 'rgba(13,24,21,0.97)',
            border: `2px solid ${C.mint}`,
            color: C.mint,
            fontSize: 31,
            fontWeight: 700,
            boxShadow: `0 0 40px ${C.mint}44`,
            transform: `scale(${spring({frame: frame - 205, fps: FPS, config: {damping: 14, stiffness: 180}})})`,
            transformOrigin: 'left center',
          }}
        >
          ✓ 已确认计划，开始执行
        </div>
      )}
    </SceneStage>
  );
};

/* ---------------------------------- S3 安全审批 ---------------------------------- */
const S3Permission: React.FC = () => {
  const frame = useCurrentFrame();
  const opA = fadeWindow(frame, 0, 12, 14, 154);
  const opB = fadeWindow(frame, 146, 14, 10, 166);

  // A: InlineToolApproval 真实卡片
  const inlineBox: Box = {x: 1660, y: 540, w: 1980, h: 987.6};
  const inlineAllowCenter = center(mapRect({x: 0, y: 0, w: inlineBox.w, h: inlineBox.h}, NORM.inlineAllowBtn));
  const inlineAllowAbs = {x: inlineBox.x + inlineAllowCenter.x, y: inlineBox.y + inlineAllowCenter.y};

  // B: ToolPermissionDialog 真实许可卡
  const permBox: Box = {x: 210, y: 460, w: 1180, h: 1154.9};
  const permAllowCenter = center(mapRect({x: 0, y: 0, w: permBox.w, h: permBox.h}, NORM.permAllowBtn));
  const permAllowAbs = {x: permBox.x + permAllowCenter.x, y: permBox.y + permAllowCenter.y};

  return (
    <SceneStage frame={frame} glowPos="72% 50%" glowColor="rgba(234,182,107,0.16)">
      {/* 子镜头 A：工作台对话内就地审批 */}
      <AbsoluteFill style={{opacity: opA, pointerEvents: 'none'}}>
        <div style={{position: 'absolute', left: 150, top: 340, display: 'inline-flex', padding: '10px 24px', borderRadius: 999, background: `${C.amber}22`, border: `1.5px solid ${C.amber}66`, color: C.amber, fontSize: 27, fontWeight: 600}}>
          特色 03A · 对话内就地审批
        </div>
        <div style={{position: 'absolute', left: 150, top: 446, fontSize: 106, fontWeight: 700, lineHeight: 1.22, color: C.text1}}>
          <div>执行命令前，</div>
          <div>先问你一声</div>
        </div>
        <div style={{position: 'absolute', left: 150, top: 746, width: 1320, fontSize: 38, lineHeight: 1.55, color: C.text2}}>
          命令原文与参数直接嵌在对话流里展示。不打断阅读，也不让高风险操作悄悄溜过去。
        </div>
        <PillRow x={150} y={1050} w={1300} accent={C.amber} title="命令与参数完整透明" desc="运行环境、工作目录、命令行一眼看清" rightTag="shell_exec" opacity={ease(frame, 18, 38)} />
        <PillRow x={150} y={1174} w={1300} accent={C.brand} title="权限粒度由你决定" desc="允许一次 / 本任务内允许 / 拒绝" opacity={ease(frame, 32, 52)} />
        <PillRow x={150} y={1298} w={1300} accent={C.mint} title="超时与拒绝默认不执行" desc="安全兜底，Agent 不会绕过你的决定" opacity={ease(frame, 46, 66)} />

        <CardFrame id="s3-inline-card" box={inlineBox} src="ui/v3-inline-approval-card.png" glow="rgba(234,182,107,0.24)">
          <TargetRing id="s3-inline-allow-ring" rect={mapRect({x: 0, y: 0, w: inlineBox.w, h: inlineBox.h}, NORM.inlineAllowBtn)} color={frame >= 112 ? C.mint : C.amber} frame={frame} opacity={ease(frame, 40, 62)} pad={10} />
          {frame >= 114 && (
            <div data-callout-id="s3-inline-approved" style={{position: 'absolute', left: 735, top: 768, padding: '16px 28px', borderRadius: 999, background: 'rgba(13,24,21,0.97)', border: `2px solid ${C.mint}`, color: C.mint, fontSize: 30, fontWeight: 700, boxShadow: `0 0 34px ${C.mint}44`}}>
              ✓ 已授权，继续沙箱执行
            </div>
          )}
        </CardFrame>

        <Cursor
          frame={frame}
          clickFrame={112}
          opacity={1 - ease(frame, 124, 140)}
          points={[
            {f: 30, x: 2820, y: 1620},
            {f: 88, x: 2150, y: 1460},
            {f: 106, x: inlineAllowAbs.x, y: inlineAllowAbs.y},
          ]}
        />
      </AbsoluteFill>

      {/* 子镜头 B：跨页面全局许可弹窗 */}
      <AbsoluteFill style={{opacity: opB, pointerEvents: 'none'}}>
        <div style={{position: 'absolute', left: 210, top: 280, fontSize: 64, fontWeight: 700, color: C.text1, opacity: opB}}>
          <span style={{color: C.amber}}>特色 03B · 全局许可弹窗</span>
          <span style={{fontSize: 38, color: C.text2, marginLeft: 30, fontWeight: 500}}>离开工作台，也不会漏掉授权</span>
        </div>

        <CardFrame id="s3-perm-card" box={permBox} src="ui/v3-permission-card.png" glow="rgba(234,182,107,0.25)">
          <TargetRing id="s3-perm-cmd-ring" rect={mapRect({x: 0, y: 0, w: permBox.w, h: permBox.h}, NORM.permCommand)} color={C.brand} frame={frame} opacity={0.9} pad={8} />
          <TargetRing id="s3-perm-allow-ring" rect={mapRect({x: 0, y: 0, w: permBox.w, h: permBox.h}, NORM.permAllowBtn)} color={frame >= 258 ? C.mint : C.amber} frame={frame} opacity={1} pad={10} />
          {frame >= 260 && (
            <div data-callout-id="s3-perm-approved" style={{position: 'absolute', left: 620, top: 888, padding: '14px 24px', borderRadius: 999, background: 'rgba(13,24,21,0.97)', border: `2px solid ${C.mint}`, color: C.mint, fontSize: 27, fontWeight: 700}}>
              ✓ 已允许一次
            </div>
          )}
        </CardFrame>

        {/* 右侧真实全页弹窗 */}
        <div
          data-card-id="s3-perm-full"
          style={{
            position: 'absolute',
            left: 1580,
            top: 470,
            width: 2100,
            height: 1181.25,
            borderRadius: 28,
            overflow: 'hidden',
            border: '1.5px solid rgba(255,255,255,0.14)',
            boxShadow: '0 36px 90px rgba(0,0,0,0.55)',
          }}
        >
          <Img src={staticFile('ui/v3-dialog-permission-full.png')} style={{width: '100%', height: '100%', display: 'block'}} />
        </div>
        <div style={{position: 'absolute', left: 1580, top: 1710, width: 2100, display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
          <div style={{fontSize: 32, color: C.text2}}>同一授权机制覆盖全局任意页面：命令、风险、超时倒计时同时呈现</div>
          <div style={{display: 'flex', gap: 16}}>
            {['允许一次', '本任务内允许', '拒绝'].map((t, i) => (
              <span key={t} style={{padding: '10px 22px', borderRadius: 12, fontSize: 26, fontWeight: 600, background: i === 0 ? `${C.amber}26` : 'rgba(255,255,255,0.06)', color: i === 0 ? C.amber : C.text2, border: `1px solid ${i === 0 ? C.amber + '66' : 'rgba(255,255,255,0.12)'}`}}>
                {t}
              </span>
            ))}
          </div>
        </div>

        <Cursor
          frame={frame}
          clickFrame={258}
          opacity={1 - ease(frame, 272, 288)}
          points={[
            {f: 182, x: 860, y: 1660},
            {f: 236, x: 520, y: 1480},
            {f: 252, x: permAllowAbs.x, y: permAllowAbs.y},
          ]}
        />
      </AbsoluteFill>
    </SceneStage>
  );
};

/* ---------------------------------- S4 沙箱执行 ---------------------------------- */
const S4Sandbox: React.FC = () => {
  const frame = useCurrentFrame();
  const treeBox: Box = {x: 1720, y: 210, w: 1145.5, h: 1760};
  return (
    <SceneStage frame={frame} glowPos="60% 50%" glowColor="rgba(91,157,255,0.16)">
      <div style={{position: 'absolute', left: 150, top: 310, display: 'inline-flex', padding: '10px 24px', borderRadius: 999, background: `${C.blue}22`, border: `1.5px solid ${C.blue}66`, color: C.blue, fontSize: 27, fontWeight: 600}}>
        特色 04 · 多工具协同与沙箱执行
      </div>
      <div style={{position: 'absolute', left: 150, top: 416, fontSize: 106, fontWeight: 700, lineHeight: 1.22, color: C.text1}}>
        <div>工具接力干活，</div>
        <div>过程全透明</div>
      </div>
      <div style={{position: 'absolute', left: 150, top: 716, width: 1360, fontSize: 38, lineHeight: 1.55, color: C.text2}}>
        从找票据、读票据到生成报表、设提醒，每一次工具调用都在执行树里实时展开。
      </div>

      {[
        {tool: 'file_search', text: '检索到 24 个本月票据文件', tag: '已完成', accent: C.mint, at: 10},
        {tool: 'office_read', text: '核对 24 笔报销，合计 ¥18,640.00', tag: '已完成', accent: C.mint, at: 65},
        {tool: 'code_exec', text: '沙箱内汇总生成 Excel 与 Word', tag: '执行中', accent: C.amber, at: 120},
        {tool: 'daymind_create_task', text: '准备创建周五 17:30 日程提醒', tag: '待执行', accent: C.text3, at: 175},
      ].map((item, i) => (
        <div key={item.tool} style={{position: 'absolute', left: 150, top: 1090 + i * 152, width: 1420, height: 124, boxSizing: 'border-box', borderRadius: 24, padding: '0 32px', background: 'rgba(255,255,255,0.045)', border: `1.5px solid ${item.accent}44`, display: 'flex', alignItems: 'center', gap: 24, opacity: ease(frame, item.at - 14, item.at + 6)}}>
          <span style={{fontFamily: FONT_MONO, fontSize: 27, fontWeight: 500, color: item.accent, width: 330, flexShrink: 0}}>{item.tool}</span>
          <span style={{fontSize: 31, color: C.text1, fontWeight: 600, flex: 1}}>{item.text}</span>
          <span style={{fontSize: 25, color: item.accent, fontWeight: 600, padding: '6px 18px', borderRadius: 99, background: `${item.accent}1C`}}>{item.tag}</span>
        </div>
      ))}

      <div
        data-card-id="s4-tree-card"
        style={{
          position: 'absolute',
          left: treeBox.x,
          top: treeBox.y,
          width: treeBox.w,
          height: treeBox.h,
          borderRadius: 28,
          background: '#12131D',
          border: `1.5px solid ${C.blue}44`,
          boxShadow: '0 36px 90px rgba(0,0,0,0.55)',
          overflow: 'hidden',
          opacity: ease(frame, 6, 26),
        }}
      >
        <Img src={staticFile('ui/v3-exec-tree-card.png')} style={{width: '100%', height: '100%', display: 'block'}} />
      </div>

      <GlassCallout
        id="s4-right-safety"
        box={{x: 2950, y: 430, w: 740, h: 1340}}
        tag="执行边界有保障"
        title={['放手干活，', '但有边界']}
        accent={C.mint}
        titleSize={64}
        lines={[
          '真实工具注册与权限校验',
          '代码与命令在沙箱内隔离运行',
          '命令原文与参数全程可回看',
          '产物自动归档到当前任务',
          '跨应用能力按契约统一派发',
        ]}
        bodySize={31}
      />
    </SceneStage>
  );
};

/* ---------------------------------- S5 生态交付 ---------------------------------- */
const S5Delivery: React.FC = () => {
  const frame = useCurrentFrame();
  const compBox: Box = {x: 150, y: 540, w: 1780, h: 926.5};
  const firstFileAbs = mapRect(compBox, NORM.completionFirstFile);
  const fileCenter = center(firstFileAbs);

  const dmBox: Box = {x: 2140, y: 540, w: 1480, h: 477.5};
  const dispBox: Box = {x: 2140, y: 1130, w: 923, h: 870};

  return (
    <SceneStage frame={frame} glowPos="62% 58%" glowColor="rgba(82,201,160,0.14)">
      <div style={{position: 'absolute', left: 150, top: 166, display: 'inline-flex', padding: '10px 24px', borderRadius: 999, background: `${C.mint}22`, border: `1.5px solid ${C.mint}66`, color: C.mint, fontSize: 27, fontWeight: 600}}>
        特色 05 · 交付与生态联动
      </div>
      <div style={{position: 'absolute', left: 150, top: 254, fontSize: 86, fontWeight: 700, color: C.text1, letterSpacing: 1}}>
        不只交出文件，连后续提醒也一起办好
      </div>
      <div style={{position: 'absolute', left: 150, top: 386, fontSize: 37, color: C.text2}}>
        产物卡直接下载与预览 · 日程自动同步 DayMind · 成果一键派发到 Kwey 归档
      </div>

      {/* 左：任务完成摘要真实卡 */}
      <CardFrame id="s5-completion-card" box={compBox} src="ui/v3-completion-card.png" glow="rgba(82,201,160,0.2)" opacity={ease(frame, 4, 22)}>
        <TargetRing id="s5-first-file-ring" rect={mapRect({x: 0, y: 0, w: compBox.w, h: compBox.h}, NORM.completionFirstFile)} color={frame >= 135 ? C.mint : C.brand} frame={frame} opacity={ease(frame, 50, 72)} pad={10} />
      </CardFrame>

      {[
        {big: '24 笔', small: '本月报销票据已核对', accent: C.brand},
        {big: '¥18,640', small: '报销总额 · 沙箱汇总', accent: C.mint},
        {big: '2 份文件', small: 'Excel 汇总表 + Word 说明', accent: C.blue},
      ].map((s, i) => (
        <div key={s.big} data-callout-id={`s5-stat-${i}`} style={{position: 'absolute', left: 150 + i * 607, top: 1520, width: 566, height: 190, boxSizing: 'border-box', borderRadius: 26, padding: '28px 34px', background: 'rgba(255,255,255,0.04)', border: `1.5px solid ${s.accent}44`, opacity: ease(frame, 20 + i * 10, 40 + i * 10)}}>
          <div style={{fontSize: 54, fontWeight: 700, color: s.accent, fontFamily: FONT_CN}}>{s.big}</div>
          <div style={{fontSize: 27, color: C.text2, marginTop: 10}}>{s.small}</div>
        </div>
      ))}

      {/* 右上：DayMind 今日日程真实切片 */}
      <CardFrame id="s5-daymind-section" box={dmBox} src="ui/v3-daymind-section.png" glow="rgba(82,201,160,0.2)" radius={20} opacity={ease(frame, 26, 46)}>
        <TargetRing id="s5-daymind-row-ring" rect={mapRect({x: 0, y: 0, w: dmBox.w, h: dmBox.h}, NORM.daymindTaskRow)} color={C.mint} frame={frame} opacity={ease(frame, 62, 80)} pad={8} />
        <div data-callout-id="s5-daymind-tag" style={{position: 'absolute', right: 26, top: 22, padding: '10px 22px', borderRadius: 999, background: 'rgba(13,24,21,0.96)', border: `1.5px solid ${C.mint}`, color: C.mint, fontSize: 24, fontWeight: 600, opacity: ease(frame, 64, 82)}}>
          ✓ 17:30 提醒已写入 DayMind
        </div>
      </CardFrame>

      {/* 右下：生态派发真实切片 + 说明面板 */}
      <CardFrame id="s5-dispatch-section" box={dispBox} src="ui/v3-dispatch-section.png" glow="rgba(155,145,247,0.2)" radius={20} opacity={ease(frame, 46, 66)}>
        <TargetRing id="s5-dispatch-item-ring" rect={mapRect({x: 0, y: 0, w: dispBox.w, h: dispBox.h}, NORM.dispatchItem)} color={C.brand} frame={frame} opacity={ease(frame, 175, 195)} pad={8} />
      </CardFrame>

      <div data-callout-id="s5-eco-panel" style={{position: 'absolute', left: 3110, top: 1130, width: 510, height: 870, boxSizing: 'border-box', borderRadius: 26, padding: '34px 32px', background: 'linear-gradient(160deg, rgba(28,29,44,0.96), rgba(16,17,26,0.97))', border: '1.5px solid rgba(255,255,255,0.12)', opacity: ease(frame, 62, 82), display: 'flex', flexDirection: 'column', gap: 22}}>
        <div style={{fontSize: 38, fontWeight: 700, color: C.text1}}>生态联动</div>
        <div style={{fontSize: 27, color: C.text2, lineHeight: 1.5}}>同一个入口，把成果送到需要的工具里</div>
        <div style={{display: 'flex', flexDirection: 'column', gap: 14, marginTop: 8}}>
          <div style={{padding: '14px 20px', borderRadius: 14, background: `${C.blue}1E`, border: `1.5px solid ${C.blue}66`, fontSize: 28, color: C.blue, fontWeight: 600}}>DayMind 日程</div>
          <div style={{padding: '14px 20px', borderRadius: 14, background: `${C.brand}1E`, border: `1.5px solid ${C.brand}66`, fontSize: 28, color: C.brandLight, fontWeight: 600}}>Kwey 笔记</div>
        </div>
        <div style={{marginTop: 'auto', padding: '14px 18px', borderRadius: 14, background: `${C.mint}1A`, color: C.mint, fontSize: 25, fontWeight: 600}}>
          已归档 · 可随时查看笔记
        </div>
      </div>

      <Cursor
        frame={frame}
        clickFrame={135}
        opacity={(1 - ease(frame, 150, 170)) * ease(frame, 60, 75)}
        points={[
          {f: 60, x: 1360, y: 1280},
          {f: 112, x: 1050, y: 1050},
          {f: 128, x: fileCenter.x - 160, y: fileCenter.y},
        ]}
      />
    </SceneStage>
  );
};

/* ---------------------------------- S6 桌宠陪伴 ---------------------------------- */
const S6Pet: React.FC = () => {
  const frame = useCurrentFrame();
  // v3-pet-deliver.png: 1056x2152（透明背景）
  const petH = 1860;
  const petW = (petH * 1056) / 2152;
  const petBox: Box = {x: 2070, y: 110, w: petW, h: petH};
  const bubbleAbs = mapRect(petBox, NORM.petBubble);
  const floatY = Math.sin(frame * 0.045) * 10;
  const petIn = spring({frame: frame - 2, fps: FPS, config: {damping: 16, stiffness: 90, mass: 1}});

  return (
    <SceneStage frame={frame} glowPos="72% 58%" glowColor="rgba(110,92,230,0.32)">
      {/* 氛围光斑 */}
      <div style={{position: 'absolute', left: 2550, top: 420, width: 1200, height: 1200, borderRadius: 9999, background: 'radial-gradient(circle, rgba(155,145,247,0.18) 0%, rgba(155,145,247,0) 70%)'}} />
      <div style={{position: 'absolute', left: 1780, top: 980, width: 900, height: 900, borderRadius: 9999, background: 'radial-gradient(circle, rgba(82,201,160,0.12) 0%, rgba(82,201,160,0) 70%)'}} />

      <div style={{position: 'absolute', left: 220, top: 300, display: 'flex', alignItems: 'center', gap: 26, opacity: ease(frame, 4, 24)}}>
        <Img src={staticFile('logo.png')} style={{width: 96, height: 96, borderRadius: 22}} />
        <span style={{fontSize: 74, fontWeight: 700, color: C.text1, letterSpacing: 1}}>Verbot</span>
        <span style={{fontSize: 52, color: C.brandLight, fontWeight: 600, marginLeft: 4}}>沃博特</span>
      </div>

      <div style={{position: 'absolute', left: 220, top: 486, fontSize: 126, fontWeight: 700, lineHeight: 1.22, color: C.text1, opacity: ease(frame, 10, 32)}}>
        <div>你交代一句，</div>
        <div>剩下的交给我</div>
      </div>

      <div style={{position: 'absolute', left: 220, top: 858, width: 1680, fontSize: 42, lineHeight: 1.6, color: C.text2, opacity: ease(frame, 20, 42)}}>
        从一声「你好沃博特」，到报表交付、日程提醒与桌面陪伴，把 AI 变成随手可用的工作伙伴。
      </div>

      {[
        {t: '随时语音唤醒', d: '免切窗口 · 一句话交代'},
        {t: '关键操作可控', d: '计划与权限都由你确认'},
        {t: '桌面陪伴交付', d: '结果主动送到你面前'},
      ].map((item, i) => (
        <div key={item.t} style={{position: 'absolute', left: 220 + i * 548, top: 1110, width: 516, height: 176, boxSizing: 'border-box', borderRadius: 26, padding: '32px 32px', background: 'rgba(255,255,255,0.05)', border: `1.5px solid ${C.brand}44`, opacity: ease(frame, 30 + i * 10, 52 + i * 10)}}>
          <div style={{fontSize: 35, fontWeight: 700, color: C.text1}}>{item.t}</div>
          <div style={{fontSize: 26, color: C.text3, marginTop: 12}}>{item.d}</div>
        </div>
      ))}

      <div style={{position: 'absolute', left: 220, top: 1420, fontSize: 28, color: C.text4, opacity: ease(frame, 60, 80)}}>
        真实前端界面录制与渲染 · 产品特色能力演示
      </div>

      {/* 右侧真实透明底桌宠 */}
      <div
        data-card-id="s6-pet-art"
        style={{
          position: 'absolute',
          left: petBox.x,
          top: petBox.y,
          width: petW,
          height: petH,
          transform: `translateY(${floatY + (1 - petIn) * 80}px)`,
          opacity: petIn,
        }}
      >
        <Img src={staticFile('ui/v3-pet-deliver.png')} style={{width: '100%', height: '100%', display: 'block', filter: 'drop-shadow(0 30px 60px rgba(0,0,0,0.5))'}} />
      </div>

      <TargetRing
        id="s6-bubble-ring"
        rect={{...bubbleAbs, y: bubbleAbs.y + floatY}}
        color={C.mint}
        frame={frame}
        opacity={ease(frame, 18, 36)}
        pad={10}
      />

      {/* 气泡右侧旁注卡（位于气泡外，零遮挡） */}
      <div
        data-callout-id="s6-bubble-note"
        style={{
          position: 'absolute',
          left: 3090,
          top: 1640,
          width: 660,
          height: 280,
          boxSizing: 'border-box',
          borderRadius: 28,
          padding: '32px 36px',
          background: 'linear-gradient(150deg, rgba(28,29,44,0.97), rgba(16,17,26,0.98))',
          border: `2px solid ${C.mint}77`,
          boxShadow: `0 24px 60px rgba(0,0,0,0.5), 0 0 40px ${C.mint}22`,
          opacity: ease(frame, 36, 56),
          transform: `translateY(${floatY + (1 - ease(frame, 36, 56)) * 30}px)`,
        }}
      >
        <div style={{fontSize: 24, color: C.mint, fontWeight: 600, marginBottom: 14}}>桌面悬浮球主动反馈</div>
        <div style={{fontSize: 32, color: C.text1, fontWeight: 600, lineHeight: 1.45}}>
          「报销表做好了，共 24 笔 ¥18,640。周五 17:30 我提醒你交。」
        </div>
      </div>
    </SceneStage>
  );
};

const HudOverlay: React.FC<{frame: number}> = ({frame}) => {
  return (
    <>
      {/* 顶部章节进度条 */}
      <div style={{position: 'absolute', left: 0, top: 0, width: 3840, height: 8, display: 'flex', gap: 6, zIndex: 100}}>
        {CHAPTERS.map((c, i) => {
          const fill = clamp01((frame - c.start) / c.dur);
          return (
            <div key={c.label} style={{flex: c.dur, height: '100%', background: 'rgba(255,255,255,0.08)', position: 'relative', overflow: 'hidden'}}>
              <div style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: `${fill * 100}%`, background: i === 0 ? C.mint : C.brand}} />
            </div>
          );
        })}
      </div>
    </>
  );
};

export const RealUiV3: React.FC = () => {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();
  const scale = width / 3840;
  return (
    <AbsoluteFill style={{background: '#07080D', overflow: 'hidden'}}>
      <Audio src={staticFile('audio/soundtrack-v3.wav')} />
      <div style={{position: 'absolute', left: 0, top: 0, width: 3840, height: 2160, transform: `scale(${scale})`, transformOrigin: '0 0'}}>
        <Sequence from={0} durationInFrames={264}>
          <S1Voice />
        </Sequence>
        <Sequence from={264} durationInFrames={276}>
          <S2Plan />
        </Sequence>
        <Sequence from={540} durationInFrames={312}>
          <S3Permission />
        </Sequence>
        <Sequence from={852} durationInFrames={252}>
          <S4Sandbox />
        </Sequence>
        <Sequence from={1104} durationInFrames={300}>
          <S5Delivery />
        </Sequence>
        <Sequence from={1404} durationInFrames={216}>
          <S6Pet />
        </Sequence>
        <HudOverlay frame={frame} />
      </div>
      {height === 1080 ? null : null}
    </AbsoluteFill>
  );
};
