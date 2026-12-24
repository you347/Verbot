import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import './theme';
import {C, FONT_CN} from './theme';
import {CHAPTERS, FPS, SHOTS, TargetRect, getTarget} from './realUi';

const DW = 3840;
const DH = 2160;
const EASE_OUT = Easing.bezier(0.22, 1, 0.36, 1);

/* ---------------------------------- 基础动效组件 ---------------------------------- */

const Rise: React.FC<{
  delay?: number;
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({delay = 0, children, style}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const s = spring({
    frame: frame - delay,
    fps,
    config: {damping: 19, stiffness: 150, mass: 0.9},
  });
  const p = Math.max(0, Math.min(1, s));
  return (
    <div
      style={{
        opacity: p,
        transform: `translateY(${(1 - p) * 38}px)`,
        ...style,
      }}
    >
      {children}
    </div>
  );
};

const SceneFade: React.FC<{
  dur: number;
  children: React.ReactNode;
  fadeIn?: number;
  fadeOut?: number;
}> = ({dur, children, fadeIn = 12, fadeOut = 12}) => {
  const frame = useCurrentFrame();
  const opIn = interpolate(frame, [0, fadeIn], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const opOut = interpolate(frame, [dur - fadeOut, dur - 1], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return <AbsoluteFill style={{opacity: Math.min(opIn, opOut)}}>{children}</AbsoluteFill>;
};

const Backdrop: React.FC<{variant?: number}> = ({variant = 0}) => {
  const frame = useCurrentFrame();
  const t = frame / FPS;
  const driftX = Math.sin(t * 0.45 + variant) * 120;
  const driftY = Math.cos(t * 0.38 + variant * 0.7) * 80;
  return (
    <AbsoluteFill style={{background: 'linear-gradient(160deg, #0B0D16 0%, #101322 48%, #090B13 100%)'}}>
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at ${24 + driftX / 40}% ${22 + driftY / 40}%, rgba(110,92,230,0.30), transparent 52%)`,
        }}
      />
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at ${82 - driftX / 50}% ${80 - driftY / 50}%, rgba(82,201,160,0.15), transparent 48%)`,
        }}
      />
      <AbsoluteFill
        style={{
          backgroundImage: 'radial-gradient(rgba(255,255,255,0.055) 1.6px, transparent 1.6px)',
          backgroundSize: '68px 68px',
          opacity: 0.7,
        }}
      />
      <AbsoluteFill
        style={{
          background: 'radial-gradient(ellipse at center, transparent 55%, rgba(4,5,10,0.55) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

const BrandMark: React.FC<{size?: number; showTagline?: boolean}> = ({size = 44, showTagline = false}) => (
  <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
    <Img src={staticFile('logo.png')} style={{width: size, height: size, objectFit: 'contain'}} />
    <span style={{fontFamily: FONT_CN, fontWeight: 700, fontSize: size * 0.68, color: C.text1, letterSpacing: '-0.02em'}}>
      Verbot
    </span>
    {showTagline && (
      <span style={{fontFamily: FONT_CN, fontSize: size * 0.48, color: C.text3, marginLeft: 6}}>
        · 桌面工作伙伴
      </span>
    )}
  </div>
);

const TopChrome: React.FC<{activeIndex: number}> = ({activeIndex}) => (
  <div data-qa="chrome" style={{position: 'absolute', left: 0, top: 0, width: DW, height: 200, pointerEvents: 'none'}}>
    <div style={{position: 'absolute', left: 220, top: 84}}>
      <BrandMark size={46} showTagline />
    </div>
    <div
      style={{
        position: 'absolute',
        right: 220,
        top: 96,
        display: 'flex',
        alignItems: 'center',
        gap: 14,
        fontFamily: FONT_CN,
      }}
    >
      {Array.from({length: 6}, (_, i) => (
        <div
          key={i}
          style={{
            width: i === activeIndex ? 52 : 16,
            height: 10,
            borderRadius: 6,
            background: i === activeIndex ? C.brand : i < activeIndex ? 'rgba(155,145,247,0.4)' : 'rgba(255,255,255,0.14)',
          }}
        />
      ))}
      <span style={{marginLeft: 14, fontSize: 26, color: C.text3, fontFamily: FONT_CN}}>
        0{activeIndex + 1} / 06
      </span>
    </div>
  </div>
);

const BulletIcon: React.FC<{kind: number; color: string}> = ({kind, color}) => {
  const d = [
    'M20 6 L9 17 L4 12',
    'M12 3 L14.5 9.5 L21 12 L14.5 14.5 L12 21 L9.5 14.5 L3 12 L9.5 9.5 Z',
    'M12 8 V12 L15 14 M21 12 A9 9 0 1 1 3 12 A9 9 0 1 1 21 12',
    'M12 3 L20 7 V12 C20 17 16.5 20 12 21 C7.5 20 4 17 4 12 V7 Z',
  ][kind % 4];
  return (
    <svg width="34" height="34" viewBox="0 0 24 24" fill="none" style={{flexShrink: 0}}>
      <circle cx="12" cy="12" r="11" fill={`${color}22`} />
      <path d={d} stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" fill="none" />
    </svg>
  );
};

/** 左侧编辑区（固定在 x=220, w=1140，右侧界面绝不进入此区域） */
const EditorialPanel: React.FC<{
  eyebrow: string;
  line1: string;
  line2: string;
  sub: string;
  bullets: string[];
  accent?: string;
  compact?: boolean;
}> = ({eyebrow, line1, line2, sub, bullets, accent = C.brand, compact = false}) => {
  const w = compact ? 1060 : 1140;
  return (
    <div
      data-qa="copy"
      style={{
        position: 'absolute',
        left: 220,
        top: compact ? 350 : 360,
        width: w,
        fontFamily: FONT_CN,
      }}
    >
      <Rise delay={4}>
        <div
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 12,
            padding: '12px 24px',
            borderRadius: 999,
            background: 'rgba(155,145,247,0.12)',
            border: `1.5px solid ${accent}55`,
            fontSize: 28,
            fontWeight: 500,
            color: C.brandLight,
            letterSpacing: '0.04em',
            marginBottom: 34,
          }}
        >
          <span style={{width: 10, height: 10, borderRadius: '50%', background: accent, boxShadow: `0 0 16px ${accent}`}} />
          {eyebrow}
        </div>
      </Rise>
      <Rise delay={10}>
        <div style={{fontSize: compact ? 84 : 90, fontWeight: 700, lineHeight: 1.2, color: C.text1, letterSpacing: '-0.02em'}}>
          {line1}
        </div>
      </Rise>
      <Rise delay={16}>
        <div
          style={{
            fontSize: compact ? 84 : 90,
            fontWeight: 700,
            lineHeight: 1.2,
            letterSpacing: '-0.02em',
            backgroundImage: `linear-gradient(95deg, ${C.brandLight} 0%, ${accent} 55%, ${C.mint} 115%)`,
            WebkitBackgroundClip: 'text',
            backgroundClip: 'text',
            color: 'transparent',
            marginBottom: 32,
            paddingBottom: 6,
          }}
        >
          {line2}
        </div>
      </Rise>
      <Rise delay={22}>
        <div
          style={{
            fontSize: 34,
            fontWeight: 400,
            lineHeight: 1.6,
            color: C.text2,
            marginBottom: 44,
            width: w - 40,
          }}
        >
          {sub}
        </div>
      </Rise>
      <div style={{display: 'flex', flexDirection: 'column', gap: 24}}>
        {bullets.map((b, i) => (
          <Rise key={i} delay={28 + i * 8}>
            <div style={{display: 'flex', alignItems: 'center', gap: 18}}>
              <BulletIcon kind={i} color={i === 0 ? C.brand : i === 1 ? C.mint : C.blue} />
              <span style={{fontSize: 31, fontWeight: 500, color: C.text1}}>{b}</span>
            </div>
          </Rise>
        ))}
      </div>
    </div>
  );
};

/* ---------------------------------- 真实界面窗口与镜头 ---------------------------------- */

interface CamKF {
  t: number;
  z: number;
  fx: number;
  fy: number;
  ax?: number;
  ay?: number;
}

interface SpotlightSpec {
  target?: string;
  rect?: TargetRect;
  from: number;
  to: number;
  label?: string;
  color?: string;
  dim?: boolean;
  labelPos?: 'above' | 'below' | 'inside-top';
}

const interpKF = (kf: CamKF[], field: 'z' | 'fx' | 'fy' | 'ax' | 'ay', frame: number, fallback: number) => {
  const times = kf.map((k) => k.t);
  const vals = kf.map((k) => (field === 'ax' || field === 'ay' ? k[field] ?? 0.5 : k[field] ?? fallback));
  return interpolate(frame, times, vals, {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: EASE_OUT,
  });
};

const SlideLayer: React.FC<{
  shot: string;
  Wf: number;
  Hf: number;
  kf: CamKF[];
  spotlights?: SpotlightSpec[];
  opacity?: number;
  dimAlpha?: number;
}> = ({shot, Wf, Hf, kf, spotlights = [], opacity = 1, dimAlpha = 0.5}) => {
  const f = useCurrentFrame();
  const s = SHOTS[shot];
  if (!s) return null;
  const H_img = (Wf * s.imageHeight) / s.imageWidth;

  const z = interpKF(kf, 'z', f, 1);
  const fx = interpKF(kf, 'fx', f, 0.5);
  const fy = interpKF(kf, 'fy', f, 0.5);
  const ax = interpKF(kf, 'ax', f, 0.5);
  const ay = interpKF(kf, 'ay', f, 0.5);

  let tx = Wf * ax - z * fx * Wf;
  let ty = Hf * ay - z * fy * H_img;
  if (z * Wf >= Wf) tx = Math.max(Wf - z * Wf, Math.min(0, tx));
  else tx = (Wf - z * Wf) / 2;
  if (z * H_img >= Hf) ty = Math.max(Hf - z * H_img, Math.min(0, ty));
  else ty = (Hf - z * H_img) / 2;

  return (
    <div style={{position: 'absolute', inset: 0, opacity}}>
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 0,
          width: Wf,
          height: Hf,
          background: '#11131C',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: 0,
            width: Wf,
            height: H_img,
            transform: `translate(${tx}px, ${ty}px) scale(${z})`,
            transformOrigin: '0 0',
          }}
        >
          <Img src={staticFile(s.file)} style={{width: Wf, height: H_img, display: 'block'}} />

          {spotlights.map((sp, idx) => {
            if (f < sp.from || f > sp.to) return null;
            const r = sp.rect || (sp.target ? s.targets[sp.target] : undefined);
            if (!r) return null;
            const enter = interpolate(f, [sp.from, sp.from + 12], [0, 1], {
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
              easing: EASE_OUT,
            });
            const exit = interpolate(f, [sp.to - 10, sp.to], [1, 0], {
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
            });
            const alpha = enter * exit;
            const spScale = spring({
              frame: f - sp.from,
              fps: FPS,
              config: {damping: 16, stiffness: 170},
            });
            const color = sp.color || C.brand;
            const rx = r.x * Wf;
            const ry = r.y * H_img;
            const rw = r.w * Wf;
            const rh = r.h * H_img;
            const pad = 12;

            // 聚光标签：按屏幕内坐标精确落位并限制在窗口框内，绝不裁切或越界
            const mode = sp.labelPos || 'auto';
            const placeBelow =
              mode === 'below' || (mode === 'auto' && ry * z + ty < 110);
            const labelText = sp.label || '';
            const estLabelW =
              Array.from(labelText).reduce((s, ch) => s + (ch.charCodeAt(0) > 255 ? 28 : 15), 0) + 56;
            const labelH = 52;
            const ringLeftScr = (rx - pad) * z + tx;
            const desiredLeftScr = Math.max(34, Math.min(Wf - estLabelW - 34, ringLeftScr));

            let desiredYScr: number;
            let originBottom = true;
            if (mode === 'inside-top') {
              desiredYScr = (ry - pad) * z + ty + 22 + labelH;
              originBottom = true;
            } else if (placeBelow) {
              desiredYScr = (ry + rh + pad) * z + ty + 20 + labelH;
              originBottom = true;
            } else {
              desiredYScr = (ry - pad) * z + ty - 20;
              originBottom = true;
            }
            // 保证整个标签矩形（高 labelH）都在窗口 [24, Hf-24] 内
            if (originBottom) {
              desiredYScr = Math.max(24 + labelH, Math.min(Hf - 24, desiredYScr));
            }
            const cssLeft = (desiredLeftScr - tx) / z;
            const cssTop = (desiredYScr - ty) / z - labelH;
            return (
              <div key={idx} style={{opacity: alpha, position: 'absolute', inset: 0}}>
                {sp.dim !== false && (
                  <>
                    <div style={{position: 'absolute', left: 0, top: 0, width: Wf, height: Math.max(0, ry - pad), background: `rgba(5,7,14,${dimAlpha})`}} />
                    <div
                      style={{
                        position: 'absolute',
                        left: 0,
                        top: ry + rh + pad,
                        width: Wf,
                        height: Math.max(0, H_img - (ry + rh + pad)),
                        background: `rgba(5,7,14,${dimAlpha})`,
                      }}
                    />
                    <div style={{position: 'absolute', left: 0, top: ry - pad, width: Math.max(0, rx - pad), height: rh + pad * 2, background: `rgba(5,7,14,${dimAlpha})`}} />
                    <div
                      style={{
                        position: 'absolute',
                        left: rx + rw + pad,
                        top: ry - pad,
                        width: Math.max(0, Wf - (rx + rw + pad)),
                        height: rh + pad * 2,
                        background: `rgba(5,7,14,${dimAlpha})`,
                      }}
                    />
                  </>
                )}
                <div
                  style={{
                    position: 'absolute',
                    left: rx - pad,
                    top: ry - pad,
                    width: rw + pad * 2,
                    height: rh + pad * 2,
                    borderRadius: 22,
                    border: `5px solid ${color}`,
                    boxShadow: `0 0 0 8px ${color}26, 0 0 60px ${color}99`,
                    transform: `scale(${0.96 + 0.04 * spScale})`,
                  }}
                />
                {sp.label && (
                  <div
                    data-qa="spot-label"
                    style={{
                      position: 'absolute',
                      left: cssLeft,
                      top: cssTop,
                      transform: `scale(${1 / z})`,
                      transformOrigin: 'bottom left',
                      background: `linear-gradient(135deg, ${color}, ${C.brandDeep})`,
                      color: '#FFFFFF',
                      fontFamily: FONT_CN,
                      fontSize: 26,
                      fontWeight: 700,
                      height: labelH,
                      display: 'flex',
                      alignItems: 'center',
                      padding: '0 24px',
                      borderRadius: 14,
                      boxShadow: `0 14px 40px rgba(0,0,0,0.45), 0 0 28px ${color}55`,
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {sp.label}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

const StageWindow: React.FC<{
  x: number;
  y: number;
  Wf: number;
  Hf: number;
  enterDelay?: number;
  tiltDeg?: number;
  children: React.ReactNode;
}> = ({x, y, Wf, Hf, enterDelay = 6, tiltDeg = 0, children}) => {
  const f = useCurrentFrame();
  const s = spring({frame: f - enterDelay, fps: FPS, config: {damping: 20, stiffness: 120}});
  const p = Math.max(0, Math.min(1, s));
  const tilt = (1 - p) * tiltDeg;
  return (
    <div
      data-qa="ui-box"
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: Wf + 12,
        height: Hf + 12,
        padding: 6,
        borderRadius: 38,
        background: 'linear-gradient(135deg, rgba(201,194,255,0.36), rgba(255,255,255,0.09) 38%, rgba(82,201,160,0.24))',
        boxShadow: '0 60px 140px rgba(0,0,0,0.6), 0 0 120px rgba(110,92,230,0.20)',
        opacity: p,
        transform: `translateY(${(1 - p) * 70}px) perspective(2400px) rotateX(${tilt}deg) rotateY(${tilt * 0.6}deg) scale(${0.95 + 0.05 * p})`,
      }}
    >
      <div style={{width: Wf, height: Hf, borderRadius: 31, overflow: 'hidden', background: '#11131C', position: 'relative'}}>
        {children}
      </div>
    </div>
  );
};

/* ---------------------------------- 各章节 ---------------------------------- */

const HookScene: React.FC = () => {
  const f = useCurrentFrame();
  const cards = [
    {shot: 'workbench-home', x: -340, y: 170, w: 2000, r: -9, d: 0},
    {shot: 'autonomy-inbox', x: 2260, y: 110, w: 1960, r: 8, d: 4},
    {shot: 'task-running', x: 940, y: 1520, w: 2100, r: -4, d: 8},
  ];
  return (
    <SceneFade dur={CHAPTERS.hook.dur} fadeOut={14}>
      <Backdrop variant={0} />
      {cards.map((c, i) => {
        const s = SHOTS[c.shot];
        const h = (c.w * s.imageHeight) / s.imageWidth;
        const drift = (f - 100) * 0.5;
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: c.x + drift * (i % 2 ? -1 : 1),
              top: c.y,
              width: c.w,
              height: h,
              borderRadius: 32,
              overflow: 'hidden',
              opacity: 0.42,
              transform: `rotate(${c.r}deg) translateY(${(f - c.d) * -0.6}px)`,
              border: '2px solid rgba(155,145,247,0.3)',
              boxShadow: '0 40px 120px rgba(0,0,0,0.6)',
              filter: 'blur(1.5px)',
            }}
          >
            <Img src={staticFile(s.file)} style={{width: c.w, height: h}} />
          </div>
        );
      })}
      <AbsoluteFill
        style={{
          background: 'radial-gradient(ellipse at 50% 46%, rgba(10,12,22,0.94) 30%, rgba(10,12,22,0.76) 58%, rgba(10,12,22,0.25) 100%)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 560,
          width: DW,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          fontFamily: FONT_CN,
        }}
      >
        <Rise delay={4}>
          <div
            style={{
              padding: '14px 34px',
              borderRadius: 999,
              background: 'rgba(155,145,247,0.15)',
              border: '1.5px solid rgba(155,145,247,0.5)',
              color: C.brandLight,
              fontSize: 34,
              fontWeight: 500,
              letterSpacing: '0.1em',
              marginBottom: 52,
            }}
          >
            VERBOT · 桌面工作伙伴
          </div>
        </Rise>
        <Rise delay={12}>
          <div style={{fontSize: 128, fontWeight: 700, color: C.text1, lineHeight: 1.2, letterSpacing: '-0.03em', marginBottom: 12}}>
            不只是陪你聊天，
          </div>
        </Rise>
        <Rise delay={20}>
          <div
            style={{
              fontSize: 142,
              fontWeight: 700,
              lineHeight: 1.2,
              letterSpacing: '-0.03em',
              backgroundImage: `linear-gradient(95deg, ${C.brandLight}, ${C.brand} 50%, ${C.mint})`,
              WebkitBackgroundClip: 'text',
              backgroundClip: 'text',
              color: 'transparent',
              paddingBottom: 10,
            }}
          >
            而是替你把事做完。
          </div>
        </Rise>
        <Rise delay={40}>
          <div style={{display: 'flex', gap: 28, marginTop: 86}}>
            {['语音唤醒', '一句话交代', '主动提案', '定时交付', '长期记忆'].map((t) => (
              <div
                key={t}
                style={{
                  padding: '14px 32px',
                  borderRadius: 16,
                  background: 'rgba(255,255,255,0.055)',
                  border: '1px solid rgba(255,255,255,0.12)',
                  color: C.text2,
                  fontSize: 32,
                  fontWeight: 500,
                }}
              >
                {t}
              </div>
            ))}
          </div>
        </Rise>
      </div>
    </SceneFade>
  );
};

const BriefScene: React.FC = () => {
  const Wf = 2160;
  const Hf = (Wf * SHOTS['voice-typing'].imageHeight) / SHOTS['voice-typing'].imageWidth;
  const r = getTarget('voice-typing', 'composer')!;
  return (
    <SceneFade dur={CHAPTERS.brief.dur}>
      <Backdrop variant={1} />
      <EditorialPanel
        eyebrow="特色 01 · 一句话交代任务"
        line1="不用一步步教，"
        line2="说清目标就够了。"
        sub="「整理例会纪要、对比竞品价格、五点前交周报」——它自己拆解步骤、调用工具、按时交付。"
        bullets={['理解一整句话的目标', '自动拆解执行步骤', '直接生成 Word / Excel 成品']}
      />
      <TopChrome activeIndex={0} />
      <StageWindow x={1500} y={465} Wf={Wf} Hf={Hf} tiltDeg={8}>
        <SlideLayer
          shot="voice-typing"
          Wf={Wf}
          Hf={Hf}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 88, z: 1.02, fx: 0.5, fy: 0.5},
            {t: 150, z: 1.38, fx: r.x + r.w / 2, fy: r.y + r.h / 2, ax: 0.5, ay: 0.5},
            {t: 275, z: 1.44, fx: r.x + r.w / 2, fy: r.y + r.h / 2, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {target: 'composer', from: 95, to: 275, label: '一句话说清目标，剩下的交给 Verbot', color: C.brand},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const ProcessScene: React.FC = () => {
  const Wf = 2180;
  const Hf = (Wf * SHOTS['task-running'].imageHeight) / SHOTS['task-running'].imageWidth;
  const r = getTarget('task-running', 'tracker')!;
  return (
    <SceneFade dur={CHAPTERS.process.dur}>
      <Backdrop variant={2} />
      <EditorialPanel
        eyebrow="特色 02 · 过程透明可接管"
        line1="它做的每一步，"
        line2="你都看得见。"
        sub="进度百分比、当前在做什么、派了谁去协作——实时呈现在执行面板里；方向不对，随时调整计划。"
        bullets={['步骤与进度实时更新', '多 Agent 子任务并行协作', '随时改计划或暂停任务']}
      />
      <TopChrome activeIndex={1} />
      <StageWindow x={1500} y={455} Wf={Wf} Hf={Hf} tiltDeg={7}>
        <SlideLayer
          shot="task-running"
          Wf={Wf}
          Hf={Hf}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 80, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 150, z: 1.62, fx: r.x + r.w / 2, fy: r.y + r.h / 2, ax: 0.5, ay: 0.5},
            {t: 275, z: 1.68, fx: r.x + r.w / 2, fy: r.y + r.h / 2, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {target: 'tracker', from: 20, to: 92, label: '实时执行面板', color: C.mint, labelPos: 'inside-top'},
            {target: 'tracker', from: 92, to: 275, label: '进度、协作与步骤一目了然', color: C.mint, labelPos: 'inside-top'},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const VoiceScene: React.FC = () => {
  const f = useCurrentFrame();
  const petW = 1368;
  const petH = 1680;
  const petX = 1156;
  const petY = 220;
  const swapF = 190;

  const capW = 1040;
  const capH = 1720;
  const capX = 2420;
  const capY = 280;
  const rCap = getTarget('voice-capture', 'captureCard')!;
  const rFill = getTarget('voice-filled', 'recognized')!;

  const fadeA = interpolate(f, [165, 190], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const fadeB = interpolate(f, [165, 190], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});

  return (
    <SceneFade dur={CHAPTERS.voice.dur}>
      <Backdrop variant={3} />
      <EditorialPanel
        compact
        eyebrow="特色 03 · 语音唤醒与桌面助手"
        line1="喊一声，"
        line2="它就在你身边。"
        sub="说出「你好沃博特」即可唤醒；什么时候开始收音、还剩多久，界面实时显示，说完自动整理成指令。"
        bullets={['桌面悬浮球随时应答', '开始录音与剩余时长可见', '唤醒指令自动填入与执行']}
        accent={C.mint}
      />
      <TopChrome activeIndex={2} />

      {/* 悬浮球舞台光环 */}
      <div
        style={{
          position: 'absolute',
          left: 1360,
          top: 1720,
          width: 860,
          height: 170,
          borderRadius: '50%',
          background: 'radial-gradient(ellipse at center, rgba(155,145,247,0.34), rgba(82,201,160,0.12) 55%, transparent 75%)',
          filter: 'blur(6px)',
        }}
      />

      {/* 悬浮球真实界面：listen -> reply 同一坐标交叉淡入 */}
      <div data-qa="pet-box" style={{position: 'absolute', left: petX + petW * 0.23, top: petY + 60, width: petW * 0.54, height: petH - 40}}>
        <Img
          src={staticFile(SHOTS['pet-listen'].file)}
          style={{position: 'absolute', left: petX - (petX + petW * 0.23), top: petY - (petY + 60), width: petW, height: petH, opacity: fadeA}}
        />
        <Img
          src={staticFile(SHOTS['pet-reply'].file)}
          style={{position: 'absolute', left: petX - (petX + petW * 0.23), top: petY - (petY + 60), width: petW, height: petH, opacity: fadeB}}
        />
      </div>

      {/* 悬浮球上方状态胶囊 */}
      <div
        style={{
          position: 'absolute',
          left: 1490,
          top: 192,
          width: 720,
          display: 'flex',
          justifyContent: 'center',
          fontFamily: FONT_CN,
        }}
      >
        <div
          style={{
            padding: '12px 28px',
            borderRadius: 999,
            background: f < swapF ? 'rgba(82,201,160,0.16)' : 'rgba(155,145,247,0.2)',
            border: `1.5px solid ${f < swapF ? C.mint : C.brand}66`,
            color: f < swapF ? C.mint : C.brandLight,
            fontSize: 27,
            fontWeight: 500,
          }}
        >
          {f < swapF ? '唤醒词命中 · 正在聆听你的指令' : '办完后 · 悬浮球语音汇报结果'}
        </div>
      </div>

      {/* 右侧语音中心真实面板（收音动画 -> 文本填入） */}
      <StageWindow x={capX} y={capY} Wf={capW} Hf={capH} enterDelay={10} tiltDeg={5}>
        <SlideLayer
          shot="voice-capture"
          Wf={capW}
          Hf={capH}
          opacity={fadeA}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 38, z: 1, fx: 0.5, fy: 0.5},
            {t: 95, z: 1.34, fx: rCap.x + rCap.w / 2, fy: rCap.y + rCap.h / 2, ax: 0.5, ay: 0.62},
            {t: 175, z: 1.38, fx: rCap.x + rCap.w / 2, fy: rCap.y + rCap.h / 2, ax: 0.5, ay: 0.62},
          ]}
          spotlights={[
            {target: 'captureCard', from: 30, to: 175, label: '开始录制与剩余时长实时显示', color: C.mint, labelPos: 'above'},
          ]}
        />
        <SlideLayer
          shot="voice-filled"
          Wf={capW}
          Hf={capH}
          opacity={fadeB}
          kf={[
            {t: 165, z: 1, fx: 0.5, fy: 0.5},
            {t: 225, z: 1, fx: 0.5, fy: 0.5},
            {t: 275, z: 1.32, fx: rFill.x + rFill.w / 2, fy: rFill.y + rFill.h / 2, ax: 0.5, ay: 0.36},
            {t: 340, z: 1.36, fx: rFill.x + rFill.w / 2, fy: rFill.y + rFill.h / 2, ax: 0.5, ay: 0.36},
          ]}
          spotlights={[
            {target: 'recognized', from: 190, to: 340, label: '语音指令自动落入输入框', color: C.brand, labelPos: 'below'},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const ControlScene: React.FC = () => {
  const Wf = 2200;
  const Hf = (Wf * SHOTS['needs-me'].imageHeight) / SHOTS['needs-me'].imageWidth;
  const rb = getTarget('needs-me', 'body')!;
  const rl = getTarget('autonomy-inbox', 'listArea')!;
  const ra = getTarget('autonomy-inbox', 'approveBtn')!;

  return (
    <SceneFade dur={CHAPTERS.control.dur}>
      <Backdrop variant={4} />
      <EditorialPanel
        eyebrow="特色 04 · 自主推进，人类拍板"
        line1="它主动往前跑，"
        line2="决定权在你手里。"
        sub="持续盯着目标、主动发现风险，把拿不准的事放进「需要我」；提案只有经你批准才会执行。"
        bullets={['待确认事项一处汇总', '竞品变化与风险主动提案', '不批准，绝不擅自执行']}
      />
      <TopChrome activeIndex={3} />
      <StageWindow x={1500} y={380} Wf={Wf} Hf={Hf} tiltDeg={7}>
        <SlideLayer
          shot="needs-me"
          Wf={Wf}
          Hf={Hf}
          opacity={interpolate(useCurrentFrame(), [145, 165], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 60, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 130, z: 1.16, fx: rb.x + rb.w / 2, fy: rb.y + rb.h / 2, ax: 0.5, ay: 0.5},
            {t: 165, z: 1.18, fx: rb.x + rb.w / 2, fy: rb.y + rb.h / 2, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {rect: {x: 0.2, y: 0.06, w: 0.6, h: 0.6, label: ''}, from: 28, to: 160, label: '「需要我」个人工作收件箱', color: C.brand},
          ]}
        />
        <SlideLayer
          shot="autonomy-inbox"
          Wf={Wf}
          Hf={Hf}
          opacity={interpolate(useCurrentFrame(), [145, 165], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}
          kf={[
            {t: 145, z: 1, fx: 0.5, fy: 0.5},
            {t: 210, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 272, z: 1.28, fx: 0.52, fy: rl.y + rl.h / 2, ax: 0.5, ay: 0.5},
            {t: 335, z: 1.3, fx: 0.52, fy: rl.y + rl.h / 2, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {target: 'listArea', from: 170, to: 335, label: '竞品降价风险整理成提案', color: C.brand},
            {target: 'approveBtn', from: 196, to: 335, label: '点批准才执行', color: C.mint, dim: false, labelPos: 'below'},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const ProactiveScene: React.FC = () => {
  const Wf = 2200;
  const Hf = (Wf * SHOTS['schedules'].imageHeight) / SHOTS['schedules'].imageWidth;
  const rl = getTarget('schedules', 'table')!;
  const rc = getTarget('reports', 'firstCard')!;
  const f = useCurrentFrame();

  return (
    <SceneFade dur={CHAPTERS.proactive.dur}>
      <Backdrop variant={5} />
      <EditorialPanel
        eyebrow="特色 05 · 主动服务与成品交付"
        line1="到点自己干，"
        line2="交上来的就是成品。"
        sub="晨报、周报、风险巡检定时执行；交付的是带结论和依据的 Word、Excel 简报，不只是聊天记录。"
        bullets={['定时日程到点自动触发', '执行结果生成结构化简报', '文件产出与证据随时回看']}
        accent={C.blue}
      />
      <TopChrome activeIndex={4} />
      <StageWindow x={1500} y={380} Wf={Wf} Hf={Hf} tiltDeg={7}>
        <SlideLayer
          shot="schedules"
          Wf={Wf}
          Hf={Hf}
          opacity={interpolate(f, [125, 145], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 45, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 110, z: 1.24, fx: rl.x + rl.w * 0.35, fy: rl.y + rl.h * 0.4, ax: 0.5, ay: 0.5},
            {t: 145, z: 1.26, fx: rl.x + rl.w * 0.35, fy: rl.y + rl.h * 0.4, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {target: 'firstRow', from: 24, to: 140, label: '每日 09:30 竞品晨报 · 定时自动执行', color: C.blue},
          ]}
        />
        <SlideLayer
          shot="reports"
          Wf={Wf}
          Hf={Hf}
          opacity={interpolate(f, [125, 145], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}
          kf={[
            {t: 125, z: 1, fx: 0.5, fy: 0.5},
            {t: 170, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 235, z: 1.32, fx: rc.x + rc.w / 2, fy: rc.y + rc.h / 2, ax: 0.5, ay: 0.5},
            {t: 300, z: 1.36, fx: rc.x + rc.w / 2, fy: rc.y + rc.h / 2, ax: 0.5, ay: 0.5},
          ]}
          spotlights={[
            {target: 'firstCard', from: 150, to: 300, label: '结论 + 对比表格成品简报', color: C.mint},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const MemoryScene: React.FC = () => {
  const Wf = 2140;
  const Hf = (Wf * SHOTS.memory.imageHeight) / SHOTS.memory.imageWidth;
  const rm = getTarget('memory', 'metrics')!;
  const rr = getTarget('memory', 'review')!;

  return (
    <SceneFade dur={CHAPTERS.memory.dur}>
      <Backdrop variant={6} />
      <EditorialPanel
        eyebrow="特色 06 · 长期记忆越用越懂你"
        line1="你的偏好，它记得；"
        line2="入库规矩，由你定。"
        sub="记住你的汇报风格、关注竞品与作息习惯；AI 新抽取的记忆要经过你批准才会进入共享记忆。"
        bullets={['偏好、习惯与项目背景持续积累', '新记忆人工审核后才入库', '跨会话记住重要约定']}
        accent={C.brandLight}
      />
      <TopChrome activeIndex={5} />
      <StageWindow x={1500} y={350} Wf={Wf} Hf={Hf} tiltDeg={6}>
        <SlideLayer
          shot="memory"
          Wf={Wf}
          Hf={Hf}
          kf={[
            {t: 0, z: 1, fx: 0.5, fy: 0.5},
            {t: 55, z: 1.0, fx: 0.5, fy: 0.5},
            {t: 118, z: 1.32, fx: rm.x + rm.w / 2, fy: rm.y + rm.h / 2, ax: 0.5, ay: 0.5},
            {t: 140, z: 1.32, fx: rm.x + rm.w / 2, fy: rm.y + rm.h / 2, ax: 0.5, ay: 0.5},
            {t: 195, z: 1.3, fx: rr.x + rr.w / 2, fy: rr.y + rr.h / 2, ax: 0.5, ay: 0.52},
            {t: 238, z: 1.32, fx: rr.x + rr.w / 2, fy: rr.y + rr.h / 2, ax: 0.5, ay: 0.52},
          ]}
          spotlights={[
            {target: 'metrics', from: 20, to: 138, label: '你的偏好它记得 · 任务完成率 94.1%', color: C.brand},
            {target: 'review', from: 145, to: 238, label: '新记忆必须经你审核批准', color: C.mint},
          ]}
        />
      </StageWindow>
    </SceneFade>
  );
};

const FinaleScene: React.FC = () => {
  const orbit = [
    {shot: 'voice-capture', x: 470, y: 260, w: 360, r: -7},
    {shot: 'needs-me', x: 280, y: 1380, w: 660, r: -4},
    {shot: 'autonomy-inbox', x: 2860, y: 280, w: 680, r: 5},
    {shot: 'reports', x: 2890, y: 1440, w: 640, r: 6},
  ];
  const f = useCurrentFrame();
  return (
    <SceneFade dur={CHAPTERS.finale.dur} fadeIn={14} fadeOut={20}>
      <Backdrop variant={7} />
      {orbit.map((o, i) => {
        const s = SHOTS[o.shot];
        const h = (o.w * s.imageHeight) / s.imageWidth;
        const floatY = Math.sin((f + i * 30) * 0.04) * 12;
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: o.x,
              top: o.y + floatY,
              width: o.w,
              height: h,
              borderRadius: 24,
              overflow: 'hidden',
              opacity: 0.78,
              transform: `rotate(${o.r}deg)`,
              border: '2px solid rgba(155,145,247,0.3)',
              boxShadow: '0 40px 100px rgba(0,0,0,0.55)',
            }}
          >
            <Img src={staticFile(s.file)} style={{width: o.w, height: h}} />
          </div>
        );
      })}
      <AbsoluteFill
        style={{
          background: 'radial-gradient(ellipse at center, rgba(10,12,22,0.86) 26%, rgba(10,12,22,0.45) 62%, transparent 90%)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 610,
          width: DW,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          fontFamily: FONT_CN,
        }}
      >
        <Rise delay={6}>
          <BrandMark size={150} />
        </Rise>
        <Rise delay={20}>
          <div
            style={{
              marginTop: 44,
              fontSize: 78,
              fontWeight: 700,
              letterSpacing: '-0.02em',
              backgroundImage: `linear-gradient(95deg, #FFFFFF, ${C.brandLight} 50%, ${C.mint})`,
              WebkitBackgroundClip: 'text',
              backgroundClip: 'text',
              color: 'transparent',
            }}
          >
            把下一件事，交给 Verbot。
          </div>
        </Rise>
        <Rise delay={34}>
          <div style={{marginTop: 40, fontSize: 36, color: C.text2, letterSpacing: '0.06em'}}>
            一句话交代　·　语音唤醒　·　主动提案　·　定时交付　·　长期记忆
          </div>
        </Rise>
      </div>
    </SceneFade>
  );
};

export const VerbotRealUI: React.FC = () => {
  const {width} = useVideoConfig();
  const [fontHandle] = useState(() => delayRender('Wait for fonts'));
  useEffect(() => {
    document.fonts.ready.then(() => continueRender(fontHandle)).catch(() => continueRender(fontHandle));
  }, [fontHandle]);
  const k = width / DW;

  return (
    <AbsoluteFill style={{background: '#0B0D16', fontFamily: FONT_CN}}>
      <div style={{position: 'absolute', left: 0, top: 0, width: DW, height: DH, transform: `scale(${k})`, transformOrigin: 'top left'}}>
        <Sequence from={CHAPTERS.hook.from} durationInFrames={CHAPTERS.hook.dur}>
          <HookScene />
        </Sequence>
        <Sequence from={CHAPTERS.brief.from} durationInFrames={CHAPTERS.brief.dur}>
          <BriefScene />
        </Sequence>
        <Sequence from={CHAPTERS.process.from} durationInFrames={CHAPTERS.process.dur}>
          <ProcessScene />
        </Sequence>
        <Sequence from={CHAPTERS.voice.from} durationInFrames={CHAPTERS.voice.dur}>
          <VoiceScene />
        </Sequence>
        <Sequence from={CHAPTERS.control.from} durationInFrames={CHAPTERS.control.dur}>
          <ControlScene />
        </Sequence>
        <Sequence from={CHAPTERS.proactive.from} durationInFrames={CHAPTERS.proactive.dur}>
          <ProactiveScene />
        </Sequence>
        <Sequence from={CHAPTERS.memory.from} durationInFrames={CHAPTERS.memory.dur}>
          <MemoryScene />
        </Sequence>
        <Sequence from={CHAPTERS.finale.from} durationInFrames={CHAPTERS.finale.dur}>
          <FinaleScene />
        </Sequence>
        <Audio src={staticFile('audio/soundtrack-v2.wav')} volume={1} />
      </div>
    </AbsoluteFill>
  );
};
