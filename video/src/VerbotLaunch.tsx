import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  interpolate,
  continueRender,
  delayRender,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {C, FONT_MONO, TIMING} from './theme';
import {clamp, smoothstep, syllableEnvelope} from './audioEnvelope';
import {WaveOrb} from './components/WaveOrb';
import {VoiceCard} from './components/VoiceCard';

const STAGE_W = 1920;
const STAGE_H = 1080;

const KineticLine: React.FC<{
  text: string;
  frame: number;
  fps: number;
  startFrame: number;
  fontSize?: number;
  color?: string;
  gradient?: string;
}> = ({text, frame, fps, startFrame, fontSize = 106, color = C.text1, gradient}) => {
  const chars = Array.from(text);
  return (
    <div
      style={{
        whiteSpace: 'nowrap',
        fontSize,
        fontWeight: 700,
        lineHeight: 1.14,
        letterSpacing: '-0.03em',
        marginBottom: 8,
      }}
    >
      {chars.map((ch, i) => {
        const s = spring({
          frame: frame - startFrame - i * 3.5,
          fps,
          config: {damping: 16, stiffness: 145},
        });
        return (
          <span
            key={i}
            style={{
              display: 'inline-block',
              opacity: clamp(s, 0, 1),
              transform: `translateY(${(1 - s) * 40}px) scale(${0.95 + 0.05 * s})`,
              ...(gradient
                ? {
                    backgroundImage: gradient,
                    WebkitBackgroundClip: 'text',
                    backgroundClip: 'text',
                    color: 'transparent',
                  }
                : {color}),
            }}
          >
            {ch}
          </span>
        );
      })}
    </div>
  );
};

const FeatureBullet: React.FC<{
  frame: number;
  fps: number;
  startSec: number;
  icon: 'shield' | 'timer' | 'bolt';
  accent: string;
  text: string;
}> = ({frame, fps, startSec, icon, accent, text}) => {
  const s = spring({
    frame: frame - Math.round(startSec * fps),
    fps,
    config: {damping: 15, stiffness: 135},
  });
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 18,
        marginBottom: 20,
        opacity: clamp(s, 0, 1),
        transform: `translateX(${(1 - s) * -34}px)`,
      }}
    >
      <div
        style={{
          width: 42,
          height: 42,
          borderRadius: 12,
          background: `${accent}22`,
          border: `1px solid ${accent}55`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          flexShrink: 0,
        }}
      >
        {icon === 'shield' && (
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <path
              d="M12 3l7 3v5.5c0 4.4-3 7.8-7 9.5-4-1.7-7-5.1-7-9.5V6l7-3z"
              stroke={accent}
              strokeWidth="2"
              strokeLinejoin="round"
            />
            <path d="M8.8 12l2.2 2.2 4.4-4.4" stroke={accent} strokeWidth="2" strokeLinecap="round" />
          </svg>
        )}
        {icon === 'timer' && (
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <circle cx="12" cy="13" r="8" stroke={accent} strokeWidth="2" />
            <path d="M12 9v4.2l2.8 1.8M9 2.5h6" stroke={accent} strokeWidth="2" strokeLinecap="round" />
          </svg>
        )}
        {icon === 'bolt' && (
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <path
              d="M13 2.5L4.5 13.5H11.5L10.5 21.5L19.5 10.5H12.5L13 2.5Z"
              stroke={accent}
              strokeWidth="1.9"
              strokeLinejoin="round"
            />
          </svg>
        )}
      </div>
      <span style={{fontSize: 27, color: '#D8DBE6', fontWeight: 400, letterSpacing: '0.01em'}}>{text}</span>
    </div>
  );
};

const STATE_STEPS: Array<{code: string; label: string; color: string}> = [
  {code: 'S0', label: '本地常听', color: '#858B97'},
  {code: 'S1', label: '唤醒确认', color: C.brand},
  {code: 'S2', label: '指令收音', color: C.coral},
  {code: 'S3', label: '任务执行', color: C.mint},
];

export const VerbotLaunch: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const t = frame / fps;
  const stageScale = width / STAGE_W;

  // 确保字体完全加载后再逐帧截图
  const [fontHandle] = useState(() => delayRender('Wait for fonts'));
  useEffect(() => {
    document.fonts.ready.then(() => continueRender(fontHandle));
  }, [fontHandle]);

  const sylEnv = syllableEnvelope(t);

  // Scene 1 文案退场（4.45s -> 4.95s）
  const s1TextOut = smoothstep(4.42, 4.92, t);
  // Scene 1 整体淡出（4.8 -> 5.35）
  const s1LayerOpacity = 1 - smoothstep(4.8, 5.35, t);
  // Scene 2 背景与舞台淡入
  const s2Opacity = smoothstep(4.75, 5.35, t);

  // 3D 卡片入场弹簧 + 连续镜头缓慢推近
  const cardEnter = spring({
    frame: frame - Math.round(4.62 * fps),
    fps,
    config: {damping: 15.5, stiffness: 86, mass: 1.08},
  });
  const camSettle = smoothstep(6.4, 13.6, t);
  const rotY = interpolate(cardEnter, [0, 1], [-30, -13]) + camSettle * 7; // -30 -> -13 -> -6
  const rotX = interpolate(cardEnter, [0, 1], [22, 8]) - camSettle * 3; // 22 -> 8 -> 5
  const rotZ = interpolate(cardEnter, [0, 1], [4, 1.2]);
  const pulseScale = 1 + 0.016 * Math.exp(-Math.pow((t - TIMING.closeTime) / 0.18, 2));
  const cardScale = (0.82 + 0.18 * cardEnter) * pulseScale;
  const cardTy = (1 - cardEnter) * 120 + Math.sin(t * 1.4) * 6;

  // 顶部眉标与副标题
  const pillS = spring({frame: frame - 14, fps, config: {damping: 16, stiffness: 130}});
  const subS = spring({frame: frame - 78, fps, config: {damping: 16, stiffness: 120}});
  const titleS = spring({frame: frame - 32, fps, config: {damping: 16, stiffness: 140}});

  // 状态机流程条（当前激活节点索引）
  const activeStep = t < TIMING.wakeConfirm ? 0 : t < TIMING.speechStart ? 1 : t < TIMING.closeTime ? 2 : 3;
  const stateBarS = spring({frame: frame - Math.round(7.65 * fps), fps, config: {damping: 16, stiffness: 120}});

  // 背景光斑缓动
  const orbX1 = Math.sin(t * 0.35) * 120;
  const orbY1 = Math.cos(t * 0.28) * 70;
  const orbX2 = Math.cos(t * 0.3) * 140;

  // 噪音纹理（内联 SVG data URI，消除暗部色带，提升胶片质感）
  const noiseUri =
    "data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.5'/%3E%3C/svg%3E";

  return (
    <AbsoluteFill style={{background: C.bgDeep, fontFamily: '"Noto Sans SC", sans-serif', overflow: 'hidden'}}>
      <div
        style={{
          position: 'absolute',
          width: STAGE_W,
          height: STAGE_H,
          transform: `scale(${stageScale})`,
          transformOrigin: 'top left',
          background: 'linear-gradient(180deg, #07080C 0%, #0C0D14 100%)',
          overflow: 'hidden',
        }}
      >
        {/* 全局环境光晕 */}
        <div
          style={{
            position: 'absolute',
            left: 80 + orbX1,
            top: -260 + orbY1,
            width: 1300,
            height: 1100,
            borderRadius: '50%',
            background: 'radial-gradient(circle, rgba(155,145,247,0.19) 0%, rgba(155,145,247,0.05) 45%, transparent 70%)',
          }}
        />
        <div
          style={{
            position: 'absolute',
            right: -200 + orbX2,
            bottom: -300,
            width: 1350,
            height: 1100,
            borderRadius: '50%',
            background: 'radial-gradient(circle, rgba(91,157,255,0.14) 0%, rgba(82,201,160,0.05) 45%, transparent 70%)',
          }}
        />
        {/* 细点阵底纹（径向渐隐） */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundImage: 'radial-gradient(rgba(255,255,255,0.075) 1.2px, transparent 1.2px)',
            backgroundSize: '30px 30px',
            WebkitMaskImage: 'radial-gradient(ellipse at 50% 50%, rgba(0,0,0,0.85) 20%, transparent 78%)',
            maskImage: 'radial-gradient(ellipse at 50% 50%, rgba(0,0,0,0.85) 20%, transparent 78%)',
          }}
        />

        {/* ================= Scene 1：声波钩子 0–5s ================= */}
        <div style={{position: 'absolute', inset: 0, opacity: s1LayerOpacity}}>
          {/* 扩散冲击波环（每个音节触发一道） */}
          {TIMING.syllables.map((born, idx) => {
            const dt = t - born;
            if (dt < 0 || dt > 1.8) return null;
            const p = Easing.out(Easing.cubic)(clamp(dt / 1.8, 0, 1));
            const size = 260 + p * 1420;
            return (
              <div
                key={idx}
                style={{
                  position: 'absolute',
                  left: 960 - size / 2,
                  top: 405 - size / 2,
                  width: size,
                  height: size,
                  borderRadius: '50%',
                  border: `${2.5 * (1 - p) + 0.6}px solid rgba(${idx % 2 === 0 ? '155,145,247' : '91,157,255'},${(1 - p) * (1 - p) * 0.55})`,
                  boxShadow: `0 0 40px rgba(155,145,247,${(1 - p) * 0.18})`,
                }}
              />
            );
          })}

          {/* 顶部胶囊眉标 */}
          <div
            style={{
              position: 'absolute',
              top: 148,
              width: '100%',
              display: 'flex',
              justifyContent: 'center',
              opacity: clamp(pillS, 0, 1) * (1 - s1TextOut),
              transform: `translateY(${(1 - pillS) * -20 - s1TextOut * 30}px)`,
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 14,
                padding: '11px 26px',
                borderRadius: 999,
                background: 'rgba(155,145,247,0.1)',
                border: '1px solid rgba(155,145,247,0.3)',
                backdropFilter: 'blur(8px)',
              }}
            >
              <div
                style={{
                  width: 9,
                  height: 9,
                  borderRadius: '50%',
                  background: C.brand,
                  boxShadow: `0 0 14px ${C.brand}`,
                }}
              />
              <span
                style={{
                  fontFamily: FONT_MONO,
                  fontSize: 20,
                  color: C.brandLight,
                  letterSpacing: '0.22em',
                }}
              >
                WAKE WORD · 全局语音唤醒
              </span>
            </div>
          </div>

          {/* 中央声波球 */}
          <div
            style={{
              position: 'absolute',
              left: 960 - 205,
              top: 405 - 205,
              transform: `scale(${titleS * (1 + smoothstep(4.45, 5.2, t) * 1.9)})`,
              opacity: clamp(titleS * 1.4, 0, 1),
            }}
          >
            <WaveOrb t={t} envelope={sylEnv} size={410} bars={84} />
          </div>

          {/* 主标题：逐字弹入 */}
          <div
            style={{
              position: 'absolute',
              top: 682,
              width: '100%',
              textAlign: 'center',
              opacity: 1 - s1TextOut,
              transform: `translateY(${-s1TextOut * 36}px)`,
            }}
          >
            <div style={{fontSize: 112, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1.12}}>
              {Array.from('你好，沃博特').map((ch, i) => {
                const s = spring({
                  frame: frame - 28 - i * 4,
                  fps,
                  config: {damping: 16, stiffness: 145},
                });
                return (
                  <span
                    key={i}
                    style={{
                      display: 'inline-block',
                      opacity: clamp(s, 0, 1),
                      transform: `translateY(${(1 - s) * 44}px) scale(${0.94 + 0.06 * s})`,
                      color: C.text1,
                    }}
                  >
                    {ch}
                  </span>
                );
              })}
              <span
                style={{
                  display: 'inline-block',
                  color: C.brand,
                  opacity: clamp(titleS, 0, 1),
                  transform: `scale(${0.8 + 0.2 * titleS})`,
                }}
              >
                。
              </span>
            </div>

            <div
              style={{
                marginTop: 26,
                fontSize: 35,
                fontWeight: 400,
                color: C.text2,
                letterSpacing: '0.14em',
                opacity: clamp(subS, 0, 1),
                transform: `translateY(${(1 - subS) * 22}px)`,
              }}
            >
              一句话，让桌面开始行动
            </div>
          </div>
        </div>

        {/* 转场光环（4.45s 向外爆发扩散，衔接 Scene 2） */}
        {(() => {
          const u = clamp((t - 4.45) / 1.15, 0, 1);
          if (u <= 0 || u >= 1) return null;
          const ease = Easing.out(Easing.exp)(u);
          const size = 300 + ease * 3900;
          return (
            <div
              style={{
                position: 'absolute',
                left: 960 - size / 2,
                top: 420 - size / 2,
                width: size,
                height: size,
                borderRadius: '50%',
                border: `${26 * (1 - u) + 2}px solid rgba(186,175,255,${(1 - u) * 0.75})`,
                boxShadow: `0 0 ${120 * (1 - u)}px rgba(155,145,247,${(1 - u) * 0.55})`,
                pointerEvents: 'none',
              }}
            />
          );
        })()}

        {/* ================= Scene 2：3D 语音卡片 + 大字动效 5–14s ================= */}
        <div style={{position: 'absolute', inset: 0, opacity: s2Opacity}}>
          {/* 左侧文案区 */}
          <div style={{position: 'absolute', left: 96, top: 226, width: 580}}>
            {/* 眉标 */}
            {(() => {
              const s = spring({frame: frame - Math.round(5.22 * fps), fps, config: {damping: 16, stiffness: 135}});
              return (
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 12,
                    marginBottom: 30,
                    padding: '8px 18px',
                    borderRadius: 999,
                    background: 'rgba(155,145,247,0.1)',
                    border: '1px solid rgba(155,145,247,0.28)',
                    opacity: clamp(s, 0, 1),
                    transform: `translateY(${(1 - s) * -16}px)`,
                  }}
                >
                  <span
                    style={{
                      fontFamily: FONT_MONO,
                      fontSize: 17,
                      fontWeight: 500,
                      letterSpacing: '0.18em',
                      color: C.brandLight,
                    }}
                  >
                    VERBOT VOICE
                  </span>
                </div>
              );
            })()}

            <KineticLine text="听见你，" frame={frame} fps={fps} startFrame={Math.round(5.4 * fps)} fontSize={108} />
            <KineticLine
              text="即刻响应。"
              frame={frame}
              fps={fps}
              startFrame={Math.round(5.72 * fps)}
              fontSize={108}
              gradient="linear-gradient(98deg, #EAE6FF 0%, #B3A7FF 42%, #5B9DFF 100%)"
            />

            {/* 特性列表 */}
            <div style={{marginTop: 42}}>
              <FeatureBullet
                frame={frame}
                fps={fps}
                startSec={6.6}
                icon="shield"
                accent={C.mint}
                text="本地 VAD + KWS 离线唤醒"
              />
              <FeatureBullet
                frame={frame}
                fps={fps}
                startSec={6.95}
                icon="timer"
                accent={C.amber}
                text="12s 弹性窗口 · 0.9s 停顿收口"
              />
              <FeatureBullet
                frame={frame}
                fps={fps}
                startSec={7.3}
                icon="bolt"
                accent={C.brand}
                text="说完即办 · 直达 Agent 执行"
              />
            </div>

            {/* S0 -> S3 状态机流程微缩图 */}
            <div
              style={{
                marginTop: 20,
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                opacity: clamp(stateBarS, 0, 1),
                transform: `translateY(${(1 - stateBarS) * 24}px)`,
              }}
            >
              {STATE_STEPS.map((st, idx) => {
                const isActive = idx === activeStep;
                const isPast = idx < activeStep;
                return (
                  <React.Fragment key={st.code}>
                    <div
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        padding: '10px 10px',
                        minWidth: 100,
                        borderRadius: 15,
                        background: isActive
                          ? `${st.color}24`
                          : isPast
                            ? 'rgba(255,255,255,0.045)'
                            : 'rgba(255,255,255,0.022)',
                        border: `1.5px solid ${
                          isActive ? st.color : isPast ? 'rgba(255,255,255,0.18)' : 'rgba(255,255,255,0.08)'
                        }`,
                        boxShadow: isActive ? `0 0 28px ${st.color}33` : 'none',
                      }}
                    >
                      <span
                        style={{
                          fontFamily: FONT_MONO,
                          fontSize: 15,
                          fontWeight: 500,
                          color: isActive ? st.color : C.text3,
                        }}
                      >
                        {st.code}
                      </span>
                      <span
                        style={{
                          fontSize: 17,
                          lineHeight: 1.3,
                          fontWeight: isActive ? 600 : 400,
                          color: isActive || isPast ? C.text1 : C.text3,
                          marginTop: 4,
                        }}
                      >
                        {isPast ? `${st.label} ✓` : st.label}
                      </span>
                    </div>
                    {idx < STATE_STEPS.length - 1 && (
                      <div
                        style={{
                          width: 16,
                          height: 2,
                          background:
                            idx < activeStep
                              ? C.brand
                              : 'rgba(255,255,255,0.12)',
                          borderRadius: 2,
                        }}
                      />
                    )}
                  </React.Fragment>
                );
              })}
            </div>
          </div>

          {/* 右侧 3D 卡片（perspective 容器） */}
          <div
            style={{
              position: 'absolute',
              left: 0,
              top: 0,
              width: '100%',
              height: '100%',
              perspective: '2100px',
              perspectiveOrigin: '64% 50%',
            }}
          >
            <div
              style={{
                position: 'absolute',
                left: 740,
                top: 180,
                width: 1040,
                height: 720,
                transformStyle: 'preserve-3d',
                opacity: clamp((frame - Math.round(4.62 * fps)) / 12, 0, 1),
                transform: `translate3d(0, ${cardTy}px, 0) rotateX(${rotX}deg) rotateY(${rotY}deg) rotateZ(${rotZ}deg) scale(${cardScale})`,
              }}
            >
              <VoiceCard t={t} frame={frame} fps={fps} />
            </div>
          </div>
        </div>

        {/* 胶片暗角与极轻颗粒感 */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background:
              'radial-gradient(ellipse at 52% 50%, transparent 54%, rgba(0,0,0,0.42) 100%)',
            pointerEvents: 'none',
          }}
        />
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundImage: `url("${noiseUri}")`,
            backgroundSize: '240px 240px',
            opacity: 0.045,
            mixBlendMode: 'overlay',
            pointerEvents: 'none',
          }}
        />
      </div>

      <Audio src={staticFile('audio/soundtrack.wav')} volume={1} />
    </AbsoluteFill>
  );
};
