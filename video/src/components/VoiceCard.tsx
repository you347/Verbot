import React from 'react';
import {interpolate, spring} from 'remotion';
import {C, COMMAND_TEXT, FONT_MONO, TIMING} from '../theme';
import {clamp, commandEnvelope, formatClock, smoothstep} from '../audioEnvelope';
import {WaveOrb} from './WaveOrb';

type Phase = 'idle' | 'wake' | 'speaking' | 'silence' | 'execute' | 'done';

const phaseMeta = (
  phase: Phase,
  t: number
): {dot: string; pillBg: string; pillBorder: string; label: string; barColors: [string, string]} => {
  switch (phase) {
    case 'wake':
      return {
        dot: C.brand,
        pillBg: 'rgba(155,145,247,0.15)',
        pillBorder: 'rgba(155,145,247,0.36)',
        label: '已唤醒 · 正在收音',
        barColors: [C.brand, C.blue],
      };
    case 'speaking':
      return {
        dot: C.coral,
        pillBg: 'rgba(240,120,120,0.13)',
        pillBorder: 'rgba(240,120,120,0.34)',
        label: '指令收音中',
        barColors: [C.brand, C.blue],
      };
    case 'silence': {
      const left = Math.max(0, TIMING.closeTime - t).toFixed(1);
      return {
        dot: C.amber,
        pillBg: 'rgba(234,182,107,0.14)',
        pillBorder: 'rgba(234,182,107,0.36)',
        label: `停顿检测 · ${left}s 后收口`,
        barColors: [C.amber, C.coral],
      };
    }
    case 'execute':
      return {
        dot: C.mint,
        pillBg: 'rgba(82,201,160,0.14)',
        pillBorder: 'rgba(82,201,160,0.34)',
        label: '收口完成 · 下发任务中',
        barColors: [C.mint, '#2FA37E'],
      };
    case 'done':
      return {
        dot: C.mint,
        pillBg: 'rgba(82,201,160,0.17)',
        pillBorder: 'rgba(82,201,160,0.4)',
        label: 'Agent 已接单执行',
        barColors: [C.mint, '#3FB892'],
      };
    default:
      return {
        dot: '#858B97',
        pillBg: 'rgba(133,139,151,0.11)',
        pillBorder: 'rgba(133,139,151,0.25)',
        label: '待唤醒 · 说“你好沃博特”',
        barColors: ['#7C7F92', C.brand],
      };
  }
};

interface VoiceCardProps {
  t: number;
  frame: number;
  fps: number;
}

export const VoiceCard: React.FC<VoiceCardProps> = ({t, frame, fps}) => {
  const {wakeConfirm, speechStart, speechEnd, closeTime, dispatchDone, maxUtteranceSec} = TIMING;

  const phase: Phase =
    t < wakeConfirm
      ? 'idle'
      : t < speechStart
        ? 'wake'
        : t < speechEnd
          ? 'speaking'
          : t < closeTime
            ? 'silence'
            : t < dispatchDone
              ? 'execute'
              : 'done';

  const meta = phaseMeta(phase, t);
  // 收音计时在收口时刻（closeTime）冻结，真实模拟录音停止计时
  const elapsed = clamp(Math.min(t, closeTime) - wakeConfirm, 0, maxUtteranceSec);
  const remaining = Math.max(0, maxUtteranceSec - elapsed);
  const clockStr = formatClock(19 * 3600 + 32 * 60 + 5, elapsed);

  // 进度条：采集阶段按 12s 窗口推进；收口阶段平滑补满到 100% 表示流程完成
  const windowProgress = clamp((elapsed / maxUtteranceSec) * 100, 0, 100);
  const finishFill = interpolate(t, [closeTime, dispatchDone - 0.1], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const barPct =
    phase === 'execute' || phase === 'done'
      ? windowProgress + (100 - windowProgress) * finishFill
      : windowProgress;

  // 波形包络：指令说话包络 + 唤醒提示音余韵 + 收口后柔和衰减
  const wakeRipple =
    t >= wakeConfirm && t < speechStart
      ? 0.42 * Math.exp(-(t - wakeConfirm) * 2.2) + 0.12
      : 0;
  const closeRipple =
    t >= closeTime ? 0.36 * Math.exp(-(t - closeTime) * 2.6) : 0;
  const envelope = clamp(
    commandEnvelope(t) + wakeRipple + closeRipple + (phase === 'idle' ? 0.06 : 0.1),
    0,
    1
  );

  // 实时转写文字逐字出现
  const charCount =
    t < speechStart
      ? 0
      : Math.min(COMMAND_TEXT.length, Math.floor((t - speechStart) / 0.13) + 1);
  const shownText = COMMAND_TEXT.slice(0, charCount);
  const caretOn = Math.floor(t * 3.2) % 2 === 0;

  // 红点脉冲（仅唤醒/收音期闪动）
  const pulse =
    phase === 'wake' || phase === 'speaking'
      ? 0.55 + 0.45 * Math.sin(t * 12)
      : 1;

  // 意图解析结果胶囊出现动效
  const intentSpring = spring({
    frame: frame - Math.round(closeTime * fps),
    fps,
    config: {damping: 16, stiffness: 140},
  });

  // 悬浮徽章入场
  const badge1 = spring({
    frame: frame - Math.round(7.15 * fps),
    fps,
    config: {damping: 14, stiffness: 130},
  });
  const badge2 = spring({
    frame: frame - Math.round(dispatchDone * fps),
    fps,
    config: {damping: 13, stiffness: 150},
  });

  // 卡面高光扫过（入场落位后扫一次）
  const sheenX = interpolate(t, [5.85, 6.75], [-900, 1700], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <div style={{position: 'relative', width: 1040, height: 720, transformStyle: 'preserve-3d'}}>
      {/* 背景紫色外发光（随 3D 一起变换的底层光晕） */}
      <div
        style={{
          position: 'absolute',
          inset: 20,
          borderRadius: 48,
          boxShadow: '0 60px 160px -20px rgba(110,92,230,0.34), 0 30px 80px rgba(0,0,0,0.65)',
          background: 'rgba(110,92,230,0.12)',
          transform: 'translateZ(-30px)',
        }}
      />

      {/* 卡片主体 */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          borderRadius: 36,
          overflow: 'hidden',
          background:
            'linear-gradient(155deg, rgba(33,34,49,0.97) 0%, rgba(20,21,31,0.98) 46%, rgba(13,14,21,0.99) 100%)',
          border: '1px solid rgba(255,255,255,0.12)',
          boxShadow:
            'inset 0 1.5px 0 rgba(255,255,255,0.18), inset 0 0 0 1px rgba(255,255,255,0.03), 0 40px 90px -20px rgba(0,0,0,0.65)',
        }}
      >
        {/* 扫光 */}
        <div
          style={{
            position: 'absolute',
            top: -120,
            bottom: -120,
            left: 0,
            width: 420,
            background:
              'linear-gradient(90deg, rgba(255,255,255,0) 0%, rgba(255,255,255,0.075) 50%, rgba(255,255,255,0) 100%)',
            transform: `translateX(${sheenX}px) rotate(24deg)`,
            pointerEvents: 'none',
          }}
        />

        {/* 窗口顶栏 */}
        <div
          style={{
            height: 82,
            padding: '0 34px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid rgba(255,255,255,0.08)',
            background: 'rgba(255,255,255,0.018)',
          }}
        >
          <div style={{display: 'flex', alignItems: 'center', gap: 15}}>
            {/* 自定义品牌图标 */}
            <div
              style={{
                width: 38,
                height: 38,
                borderRadius: 11,
                background: 'linear-gradient(135deg, #B6ACFF 0%, #8B7BF2 55%, #6E5CE6 100%)',
                boxShadow: '0 4px 16px rgba(155,145,247,0.36)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                <path
                  d="M4 6.5L10.5 18.5L15 10L17.5 14.5L20 10"
                  stroke="#FFFFFF"
                  strokeWidth="2.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div style={{display: 'flex', alignItems: 'baseline', gap: 14}}>
              <span style={{fontSize: 25, fontWeight: 700, color: C.text1, letterSpacing: '-0.01em'}}>
                Verbot 语音助手
              </span>
              <span
                style={{
                  fontFamily: FONT_MONO,
                  fontSize: 14,
                  color: C.text3,
                  letterSpacing: '0.1em',
                }}
              >
                DESKTOP AGENT
              </span>
            </div>
          </div>

          <div style={{display: 'flex', alignItems: 'center', gap: 26}}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 9,
                padding: '7px 15px',
                borderRadius: 999,
                background: 'rgba(82,201,160,0.11)',
                border: '1px solid rgba(82,201,160,0.26)',
              }}
            >
              <div
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: C.mint,
                  boxShadow: '0 0 10px rgba(82,201,160,0.7)',
                }}
              />
              <span style={{fontSize: 17, color: C.mint, fontWeight: 500}}>监听已开启</span>
            </div>
            <div style={{display: 'flex', gap: 16, alignItems: 'center', opacity: 0.55}}>
              <svg width="16" height="16" viewBox="0 0 16 16">
                <path d="M3 8h10" stroke="#B4B8C5" strokeWidth="1.6" strokeLinecap="round" />
              </svg>
              <svg width="15" height="15" viewBox="0 0 16 16">
                <rect x="3" y="3" width="10" height="10" rx="2" stroke="#B4B8C5" strokeWidth="1.5" fill="none" />
              </svg>
              <svg width="15" height="15" viewBox="0 0 16 16">
                <path d="M4 4l8 8M12 4l-8 8" stroke="#B4B8C5" strokeWidth="1.6" strokeLinecap="round" />
              </svg>
            </div>
          </div>
        </div>

        {/* 卡体 */}
        <div style={{padding: '34px 42px', height: 638, boxSizing: 'border-box'}}>
          {/* 上区：左侧声波球 + 右侧收音状态 */}
          <div style={{display: 'flex', alignItems: 'center', height: 272}}>
            <div
              style={{
                width: 300,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                position: 'relative',
              }}
            >
              <WaveOrb t={t} envelope={envelope} size={238} bars={56} showCoreIcon={phase !== 'idle'} />
              <div
                style={{
                  marginTop: 4,
                  fontFamily: FONT_MONO,
                  fontSize: 14,
                  color: C.text3,
                  letterSpacing: '0.08em',
                }}
              >
                {phase === 'idle' ? 'VAD · 本地常听' : phase === 'done' ? 'DISPATCHED' : 'WAKE · ACTIVE'}
              </div>
            </div>

            <div style={{flex: 1, paddingLeft: 30}}>
              {/* 状态胶囊 */}
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 12,
                    padding: '10px 20px',
                    borderRadius: 999,
                    background: meta.pillBg,
                    border: `1px solid ${meta.pillBorder}`,
                  }}
                >
                  <div
                    style={{
                      width: 13,
                      height: 13,
                      borderRadius: '50%',
                      background: meta.dot,
                      opacity: pulse,
                      boxShadow: `0 0 ${12 * pulse + 6}px ${meta.dot}`,
                    }}
                  />
                  <span style={{fontSize: 23, fontWeight: 600, color: C.text1}}>{meta.label}</span>
                </div>
              </div>

              {/* 开始录制时刻 + 停顿倒计时 */}
              <div
                style={{
                  marginTop: 20,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  fontFamily: FONT_MONO,
                  fontSize: 18,
                }}
              >
                <span style={{color: C.text2}}>
                  {t >= wakeConfirm ? `开始录制 ${clockStr}` : '等待唤醒词命中…'}
                </span>
                {phase === 'silence' ? (
                  <span style={{color: C.amber, fontWeight: 500}}>
                    停顿剩余 {(TIMING.closeTime - t).toFixed(1)}s
                  </span>
                ) : phase === 'wake' ? (
                  <span style={{color: C.brandLight}}>请说出指令</span>
                ) : phase === 'speaking' ? (
                  <span style={{color: C.text3}}>0.9s 停顿自动收口</span>
                ) : null}
              </div>

              {/* 大计时数字 */}
              <div
                style={{
                  marginTop: 10,
                  display: 'flex',
                  alignItems: 'flex-end',
                  justifyContent: 'space-between',
                }}
              >
                <div style={{display: 'flex', alignItems: 'baseline'}}>
                  <span
                    style={{
                      fontSize: 66,
                      fontWeight: 700,
                      color: C.text1,
                      letterSpacing: '-0.045em',
                      fontVariantNumeric: 'tabular-nums',
                      lineHeight: 1.05,
                    }}
                  >
                    {elapsed.toFixed(1)}
                  </span>
                  <span style={{fontSize: 22, color: C.text3, marginLeft: 12}}>/ 12.0s 最长</span>
                </div>
                {phase === 'execute' || phase === 'done' ? (
                  <span
                    style={{
                      fontSize: 20,
                      color: C.mint,
                      fontVariantNumeric: 'tabular-nums',
                      paddingBottom: 4,
                    }}
                  >
                    采集耗时 <b>{elapsed.toFixed(1)}s</b>
                  </span>
                ) : (
                  <span
                    style={{
                      fontSize: 20,
                      color: C.text2,
                      fontVariantNumeric: 'tabular-nums',
                      paddingBottom: 4,
                    }}
                  >
                    剩余 <b style={{color: C.text1}}>{remaining.toFixed(1)}s</b>
                  </span>
                )}
              </div>

              {/* 进度条 */}
              <div
                style={{
                  marginTop: 16,
                  height: 11,
                  borderRadius: 999,
                  background: 'rgba(255,255,255,0.075)',
                  overflow: 'hidden',
                  position: 'relative',
                }}
              >
                <div
                  style={{
                    width: `${barPct}%`,
                    height: '100%',
                    borderRadius: 999,
                    background: `linear-gradient(90deg, ${meta.barColors[0]}, ${meta.barColors[1]})`,
                    boxShadow: `0 0 16px ${meta.barColors[0]}66`,
                  }}
                />
              </div>
            </div>
          </div>

          {/* 下区：实时转写与意图解析 */}
          <div
            style={{
              marginTop: 30,
              height: 222,
              borderRadius: 24,
              padding: '22px 30px',
              boxSizing: 'border-box',
              background:
                'linear-gradient(180deg, rgba(255,255,255,0.045) 0%, rgba(255,255,255,0.022) 100%)',
              border: '1px solid rgba(255,255,255,0.085)',
              position: 'relative',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
              <span
                style={{
                  fontFamily: FONT_MONO,
                  fontSize: 14,
                  color: C.text3,
                  letterSpacing: '0.14em',
                }}
              >
                实时转写 · STREAMING ASR
              </span>
              <span
                style={{
                  fontFamily: FONT_MONO,
                  fontSize: 14,
                  color: charCount > 0 ? C.brandLight : C.text4,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {phase === 'done' || phase === 'execute'
                  ? 'FINAL ✓'
                  : `${String(charCount).padStart(2, '0')} 字`}
              </span>
            </div>

            <div
              style={{
                marginTop: 18,
                fontSize: 33,
                lineHeight: 1.42,
                fontWeight: 500,
                color: charCount > 0 ? C.text1 : C.text4,
                minHeight: 48,
                letterSpacing: '0.01em',
              }}
            >
              {charCount > 0 ? shownText : '等待你说出指令…'}
              {charCount > 0 && phase !== 'done' && phase !== 'execute' && (
                <span style={{color: C.brand, opacity: caretOn ? 1 : 0, marginLeft: 4}}>▍</span>
              )}
            </div>

            {/* 意图解析结果标签（收口后弹出） */}
            <div
              style={{
                marginTop: 22,
                display: 'flex',
                alignItems: 'center',
                gap: 12,
                opacity: clamp(intentSpring, 0, 1),
                transform: `translateY(${(1 - intentSpring) * 18}px)`,
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '7px 15px',
                  borderRadius: 10,
                  background: 'rgba(82,201,160,0.13)',
                  border: '1px solid rgba(82,201,160,0.3)',
                  color: C.mint,
                  fontSize: 18,
                  fontWeight: 500,
                }}
              >
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                  <path
                    d="M3.5 8.5l3 3 6-6.5"
                    stroke={C.mint}
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
                意图：创建任务
              </div>
              <div
                style={{
                  padding: '7px 15px',
                  borderRadius: 10,
                  background: 'rgba(155,145,247,0.12)',
                  border: '1px solid rgba(155,145,247,0.26)',
                  color: C.brandLight,
                  fontSize: 18,
                }}
              >
                分发：默认执行 Agent
              </div>
              <div
                style={{
                  padding: '7px 15px',
                  borderRadius: 10,
                  background: 'rgba(91,157,255,0.11)',
                  border: '1px solid rgba(91,157,255,0.26)',
                  color: '#9CC6FF',
                  fontSize: 18,
                  fontFamily: FONT_MONO,
                }}
              >
                workspace · Verbot
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* 悬浮徽章 1：本地 VAD 静音过滤 */}
      <div
        style={{
          position: 'absolute',
          left: 32,
          top: -48,
          transform: `translateZ(115px) scale(${0.8 + 0.2 * badge1}) translateY(${(1 - badge1) * 36}px)`,
          opacity: clamp(badge1, 0, 1),
          borderRadius: 22,
          padding: '16px 24px',
          background: 'linear-gradient(145deg, rgba(38,39,58,0.96), rgba(22,23,36,0.97))',
          border: '1px solid rgba(255,255,255,0.16)',
          boxShadow: '0 24px 50px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.16)',
          display: 'flex',
          alignItems: 'center',
          gap: 14,
        }}
      >
        <div style={{display: 'flex', alignItems: 'flex-end', gap: 4, height: 26}}>
          {[0.4, 0.95, 0.6, 1.0, 0.45].map((h, i) => (
            <div
              key={i}
              style={{
                width: 5,
                borderRadius: 3,
                height: `${(h * (0.5 + 0.5 * Math.sin(t * 9 + i * 1.3)) + 0.2) * 26}px`,
                background: i % 2 === 0 ? C.brand : C.blue,
              }}
            />
          ))}
        </div>
        <div>
          <div style={{fontSize: 19, lineHeight: 1.25, fontWeight: 600, color: C.text1}}>
            本地 VAD · 静音不送云端
          </div>
          <div style={{fontSize: 14, lineHeight: 1.25, fontFamily: FONT_MONO, color: C.mint, marginTop: 6}}>
            pre-roll 240ms · 零云端常驻开销
          </div>
        </div>
      </div>

      {/* 悬浮徽章 2：任务已创建 */}
      <div
        style={{
          position: 'absolute',
          right: 28,
          bottom: -50,
          transform: `translateZ(135px) scale(${0.78 + 0.22 * badge2}) translateY(${(1 - badge2) * 40}px)`,
          opacity: clamp(badge2, 0, 1),
          borderRadius: 22,
          padding: '18px 26px',
          background: 'linear-gradient(145deg, rgba(32,45,42,0.97), rgba(18,26,26,0.98))',
          border: '1px solid rgba(82,201,160,0.35)',
          boxShadow: '0 24px 50px rgba(0,0,0,0.5), 0 0 40px rgba(82,201,160,0.18), inset 0 1px 0 rgba(255,255,255,0.12)',
          display: 'flex',
          alignItems: 'center',
          gap: 16,
        }}
      >
        <div
          style={{
            width: 42,
            height: 42,
            borderRadius: '50%',
            background: C.mint,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 24px rgba(82,201,160,0.45)',
          }}
        >
          <svg width="22" height="22" viewBox="0 0 20 20" fill="none">
            <path
              d="M4.5 10.5l3.6 3.6L15.5 6.5"
              stroke="#0D231B"
              strokeWidth="2.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
        <div>
          <div style={{fontSize: 22, lineHeight: 1.25, fontWeight: 700, color: C.text1, fontFamily: FONT_MONO}}>
            任务 #1024 已创建
          </div>
          <div style={{fontSize: 16, lineHeight: 1.25, color: C.mint, marginTop: 6}}>
            WebSocket 实时下发 · 开始执行
          </div>
        </div>
      </div>
    </div>
  );
};
